import logging
import os
import sys
import threading
from datetime import datetime
from functools import partial

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GLib

from ..core import constants
from ..core.inference_pool import RestartableDetectionPool
from ..core.nudenet_worker import create_nudenet_detector
from ..core.scan_session import ScanSession
from ..core.utils import (
    DEFAULT_REPORT_DIR,
    classify_files_in_folder,
    count_supported_files,  # noqa: F401 - imported for test patching
    create_frame_extractor,
    create_session_state,
    detect_with_timeout,
    get_detected_result_dicts,
    get_nudenet_confidence,
    get_report_path,
    handle_results,
    make_scan_config,
    normalize_threshold,
    record_error,
    save_nudity_report,
    simplify_nudenet_results,
)


class ScanningMixin:
    """Scan lifecycle, threading, classifier creation, and progress pulse.
    Mixed into NudityDetectorWindow."""

    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------

    def _on_start_clicked(self, _button):
        self.start_scanning()

    def _on_stop_clicked(self, _button):
        self.stop_scanning()

    # ------------------------------------------------------------------
    # Scan control
    # ------------------------------------------------------------------

    def check_helloz_nsfw_server(self):
        try:
            import requests
            response = requests.get(
                self._get_helloz_nsfw_check_url(),
                timeout=self._get_helloz_nsfw_health_check_timeout(),
            )
            return response.status_code < 500
        except Exception:
            return False

    def start_scanning(self):
        folder_path = self.folder_entry.get_text().strip()
        if not folder_path:
            self._show_error('Error', 'Please select a folder to scan.')
            return
        if not os.path.isdir(folder_path):
            self._show_error('Error', 'Selected folder does not exist.')
            return
        if self._get_model() == constants.MODEL_HELLOZ_NSFW and not self.check_helloz_nsfw_server():
            self._show_error(
                'Error',
                f'Helloz NSFW server is not available at {self._get_helloz_nsfw_check_url()}\n'
                'Please start it before scanning.',
            )
            self.log_message(f'Helloz NSFW server not reachable at {self._get_helloz_nsfw_check_url()}', 'error')
            return

        self.is_processing = True
        self.detected_results = []
        self.populate_results([])
        self._scan_session = ScanSession()
        self.log_buffer.set_text('')
        self.set_controls_for_processing(True)
        self._start_progress_pulse()
        self.status_label.set_text('Scanning...')
        self.summary_label.set_text('Scan running...')
        self._total_files = 0
        self._last_populated_count = 0
        self._progress_fraction = 0.0
        scan_run_dir = os.path.join(DEFAULT_REPORT_DIR, datetime.now().strftime(constants.SCAN_RUN_DATE_FORMAT))
        self.log_message(f"Starting {self._get_model()} scan at {self.threshold_spin.get_value():.0f}% threshold")
        self.log_message(f'Source folder: {folder_path}')
        self.log_message(f'Report folder: {scan_run_dir}')
        self.log_message(
            f'Workers: {self._get_worker_thread_count()}, '
            f'detect timeout: {self._get_detect_timeout()}s, '
            f'video frame rate: 1/{self._get_video_frame_rate()}'
        )

        # Create the report folder and write an initial empty session immediately
        # so the run appears in history before any files are processed.
        try:
            os.makedirs(scan_run_dir, exist_ok=True)
            initial_report_path = get_report_path(scan_run_dir)
            initial_session = create_session_state(
                scan_config=make_scan_config(
                    source_folder=folder_path,
                    model_name=self._get_model(),
                    threshold_percent=int(self.threshold_spin.get_value()),
                    theme_mode=self._get_theme_mode(),
                ),
                results=[],
            )
            workbook_saved, session_saved = save_nudity_report([], initial_report_path, session_state=initial_session)
            if not (workbook_saved and session_saved):
                self.log_message('Warning: could not create initial report (workbook/session write failed)', 'warning')
            self.last_report_path = initial_report_path
            self.refresh_scan_history()
        except OSError as error:
            self.log_message(f'Warning: could not create initial report: {error}', 'warning')

        self.processing_thread = threading.Thread(
            target=self.process_files,
            args=(folder_path, scan_run_dir),
            daemon=True,
        )
        self.processing_thread.start()

    def stop_scanning(self):
        self.is_processing = False
        self.status_label.set_text('Stopping...')
        self.log_message('Stop requested. Pending files will be skipped as workers drain.')

    # ------------------------------------------------------------------
    # Video frame extraction
    # ------------------------------------------------------------------

    @staticmethod
    def _frame_temp_dir_base():
        """Return /dev/shm on Linux when available (RAM disk), otherwise None."""
        if sys.platform.startswith('linux') and os.path.isdir('/dev/shm'):
            return '/dev/shm'
        return None

    def extract_video_frames(self, file_path, temp_prefix):
        extractor = create_frame_extractor(
            frame_rate=self._get_video_frame_rate(),
            temp_prefix=temp_prefix,
        )
        return extractor, extractor.iter_frames(file_path)

    # ------------------------------------------------------------------
    # NudeNet classifiers
    # ------------------------------------------------------------------

    def create_nudenet_classifiers(self, existing_files, threshold_value, threshold_percent, session):
        previous_pool = getattr(self, '_nudenet_worker_pool', None)
        if isinstance(previous_pool, RestartableDetectionPool):
            previous_pool.close()
        detector = RestartableDetectionPool(
            create_nudenet_detector,
            worker_count=self._get_worker_thread_count(),
        )
        self._nudenet_worker_pool = detector

        detect_timeout = self._get_detect_timeout()

        def classify_image(file_path):
            if not self.is_processing or file_path in existing_files:
                return
            if self._verbose_log:
                GLib.idle_add(self.log_message, f'Processing image: {os.path.basename(file_path)}')
            try:
                detection_result = detect_with_timeout(detector, file_path, detect_timeout)
            except TimeoutError:
                logging.debug(
                    'Detection timed out after %ds for %s; worker process was stopped',
                    detect_timeout, file_path,
                )
                GLib.idle_add(
                    self.log_message,
                    f'Detection timed out after {detect_timeout}s and was skipped: '
                    f'{os.path.basename(file_path)}',
                    'warning',
                )
                return
            except Exception as e:
                GLib.idle_add(self.log_message, f'Detection error for {os.path.basename(file_path)}: {e}', 'error')
                return
            if detection_result is None:
                GLib.idle_add(self.log_message, f'No result returned for {os.path.basename(file_path)}', 'warning')
                return
            confidence_score = get_nudenet_confidence(detection_result)
            handle_results(
                file_path,
                confidence_score >= threshold_value,
                simplify_nudenet_results(detection_result),
                session=session,
                confidence_score=confidence_score,
                media_type='image',
                model_name='nudenet',
                threshold_percent=threshold_percent,
            )

        def classify_video(file_path):
            if not self.is_processing or file_path in existing_files:
                return
            if self._verbose_log:
                GLib.idle_add(self.log_message, f'Processing video: {os.path.basename(file_path)}')
            extractor, frame_paths = self.extract_video_frames(file_path, constants.FRAME_TEMP_DIR_PREFIX_GUI_NUDENET)
            try:
                detection_results = []
                max_confidence = 0.0
                for frame_path in frame_paths:
                    if not self.is_processing:
                        break
                    try:
                        frame_result = detect_with_timeout(detector, frame_path, detect_timeout)
                    except TimeoutError:
                        GLib.idle_add(
                            self.log_message,
                            f'Frame timed out after {detect_timeout}s — skipped: '
                            f'{os.path.basename(frame_path)} in {os.path.basename(file_path)}',
                            'warning',
                        )
                        continue
                    except Exception as e:
                        GLib.idle_add(self.log_message, f'Frame detection error for {os.path.basename(frame_path)}: {e}', 'error')
                        continue
                    if frame_result is None:
                        continue
                    simplified_frame = simplify_nudenet_results(frame_result)
                    detection_results.append(
                        {'frame': os.path.basename(frame_path), 'detections': simplified_frame}
                    )
                    max_confidence = max(max_confidence, get_nudenet_confidence(frame_result))
                    if max_confidence >= threshold_value:
                        break
                handle_results(
                    file_path,
                    max_confidence >= threshold_value,
                    detection_results,
                    session=session,
                    confidence_score=max_confidence,
                    media_type='video',
                    model_name='nudenet',
                    threshold_percent=threshold_percent,
                )
            finally:
                extractor.cleanup()

        return classify_image, classify_video

    # ------------------------------------------------------------------
    # Helloz NSFW classifiers
    # ------------------------------------------------------------------

    def request_helloz_nsfw_score(self, image_path, requests_module, helloz_nsfw_url, request_timeout, max_file_bytes=None):
        """Return the response and score, or None on HTTP failure.

        Uploads image_path with requests_module to the supplied or configured
        URL using request_timeout and the optional pre-resolved max_file_bytes.
        Raises on local size rejection, unreadable files, or request/parse errors.
        """
        request_url = helloz_nsfw_url or constants.get_helloz_nsfw_url()
        constants.ensure_helloz_nsfw_file_size(image_path, max_file_bytes)
        with open(image_path, 'rb') as image_file:
            response = requests_module.post(
                request_url,
                files={'file': image_file},
                timeout=request_timeout,
            )
        if response.status_code != 200:
            return None
        result = response.json()
        confidence_score = float(result.get('data', {}).get('nsfw', 0.0))
        return result, confidence_score

    def run_helloz_nsfw_image(self, file_path, existing_files, threshold_value, threshold_percent, requests_module, helloz_nsfw_url, request_timeout, session):
        if not self.is_processing or file_path in existing_files:
            return
        if self._verbose_log:
            GLib.idle_add(self.log_message, f'Processing image: {os.path.basename(file_path)}')
        try:
            scored_result = self.request_helloz_nsfw_score(file_path, requests_module, helloz_nsfw_url, request_timeout)
        except Exception as error:
            GLib.idle_add(self.log_message, f'Failed to classify {os.path.basename(file_path)}: {error}', 'error')
            record_error(file_path, error, threshold_percent, session, model_name=constants.MODEL_HELLOZ_NSFW)
            return
        if scored_result is None:
            GLib.idle_add(self.log_message, f'Failed to classify {os.path.basename(file_path)}', 'error')
            record_error(file_path, 'Helloz NSFW returned an unsuccessful response', threshold_percent, session, model_name=constants.MODEL_HELLOZ_NSFW)
            return
        result, confidence_score = scored_result
        handle_results(
            file_path,
            confidence_score >= threshold_value,
            result,
            session=session,
            confidence_score=confidence_score,
            media_type='image',
            model_name='helloz_nsfw',
            threshold_percent=threshold_percent,
        )

    def run_helloz_nsfw_video(self, file_path, existing_files, threshold_value, threshold_percent, requests_module, helloz_nsfw_url, request_timeout, session):
        if not self.is_processing or file_path in existing_files:
            return
        if self._verbose_log:
            GLib.idle_add(self.log_message, f'Processing video: {os.path.basename(file_path)}')
        extractor, frame_paths = self.extract_video_frames(file_path, constants.FRAME_TEMP_DIR_PREFIX_GUI_HELLOZ_NSFW)
        try:
            frame_scores = []
            max_confidence = 0.0
            skipped_frames = []
            max_file_bytes = constants.get_helloz_nsfw_max_file_bytes()
            for frame_path in frame_paths:
                if not self.is_processing:
                    break
                try:
                    scored_result = self.request_helloz_nsfw_score(
                        frame_path, requests_module, helloz_nsfw_url, request_timeout, max_file_bytes,
                    )
                except constants.HellozUploadTooLarge as error:
                    name = os.path.basename(frame_path)
                    skipped_frames.append({'frame': name, 'skipped': str(error)})
                    GLib.idle_add(self.log_message, f'Skipped frame {name}: {error}', 'warning')
                    continue
                except Exception as error:
                    GLib.idle_add(self.log_message, f'Frame classification failed: {error}', 'error')
                    continue
                if scored_result is None:
                    continue
                _result, confidence_score = scored_result
                frame_scores.append({'frame': os.path.basename(frame_path), 'unsafe_score': confidence_score})
                max_confidence = max(max_confidence, confidence_score)
                if max_confidence >= threshold_value:
                    break
            if not frame_scores:
                message = 'No video frames were successfully classified'
                if skipped_frames:
                    message += f'; {len(skipped_frames)} skipped over the {max_file_bytes}-byte upload limit'
                record_error(file_path, message, threshold_percent, session, model_name=constants.MODEL_HELLOZ_NSFW)
                GLib.idle_add(self.log_message, f'Failed to classify {os.path.basename(file_path)}', 'error')
                return
            handle_results(
                file_path,
                max_confidence >= threshold_value,
                frame_scores + skipped_frames,
                session=session,
                confidence_score=max_confidence,
                media_type='video',
                model_name='helloz_nsfw',
                threshold_percent=threshold_percent,
            )
        finally:
            extractor.cleanup()

    def create_helloz_nsfw_classifiers(self, existing_files, threshold_value, threshold_percent, session):
        import requests

        helloz_nsfw_url = self._get_helloz_nsfw_url()
        request_timeout = self._get_helloz_nsfw_request_timeout()
        return (
            partial(
                self.run_helloz_nsfw_image,
                existing_files=existing_files,
                threshold_value=threshold_value,
                threshold_percent=threshold_percent,
                requests_module=requests,
                helloz_nsfw_url=helloz_nsfw_url,
                request_timeout=request_timeout,
                session=session,
            ),
            partial(
                self.run_helloz_nsfw_video,
                existing_files=existing_files,
                threshold_value=threshold_value,
                threshold_percent=threshold_percent,
                requests_module=requests,
                helloz_nsfw_url=helloz_nsfw_url,
                request_timeout=request_timeout,
                session=session,
            ),
        )

    # ------------------------------------------------------------------
    # Main worker thread
    # ------------------------------------------------------------------

    def process_files(self, folder_path, scan_run_dir):
        model_name = self._get_model()
        threshold_percent = self.threshold_spin.get_value()
        threshold_value = normalize_threshold(threshold_percent)
        theme_mode = self._get_theme_mode()
        report_path = get_report_path(scan_run_dir)
        existing_files = set()
        update_interval = self._get_progress_interval()
        files_processed = [0]
        count_lock = threading.Lock()
        # Capture the session reference once so that a history-tab reload that
        # replaces self._scan_session cannot affect the in-flight scan.
        scan_session = self._scan_session

        # ------------------------------------------------------------------
        # Single directory walk — collect all files once.
        # ------------------------------------------------------------------
        scan_start_time = datetime.now()
        # Determine the total up front so progress reporting can be determinate.
        total_files = count_supported_files(folder_path)
        self._set_scan_total(total_files)

        # ------------------------------------------------------------------
        # Async save thread — receives (snapshot, session, path) from worker
        # threads so Excel writes never block file-processing workers.
        # ------------------------------------------------------------------
        from queue import Queue as _Queue
        _save_queue = _Queue()

        def _save_worker():
            while True:
                item = _save_queue.get()
                if item is None:
                    break
                snap, sess, path = item
                try:
                    workbook_saved, session_saved = save_nudity_report(snap, path, session_state=sess)
                    if not (workbook_saved and session_saved):
                        GLib.idle_add(
                            self.log_message,
                            f'Warning: could not save intermediate report (workbook_saved={workbook_saved}, session_saved={session_saved})',
                            'warning',
                        )
                except Exception as exc:
                    logging.exception('Intermediate report save failed: %s', exc)
                    GLib.idle_add(self.log_message, f'Warning: could not save intermediate report: {exc}', 'warning')

        save_thread = threading.Thread(target=_save_worker, daemon=True)
        save_thread.start()

        def _flush_intermediate(count):
            """Queue a partial report snapshot for async save, then push new results to UI."""
            snapshot = []
            try:
                snapshot = scan_session.get_results()
                intermediate_session = create_session_state(
                    scan_config=make_scan_config(
                        source_folder=folder_path,
                        model_name=model_name,
                        threshold_percent=threshold_percent,
                        theme_mode=theme_mode,
                    ),
                    results=snapshot,
                )
                _save_queue.put((snapshot, intermediate_session, report_path))
            except Exception:
                logging.exception(
                    'Failed to queue intermediate report snapshot at count=%s, report_path=%s, snapshot_size=%s',
                    count,
                    report_path,
                    len(snapshot),
                )

            current_results = get_detected_result_dicts(snapshot)
            detected_count = len(current_results)
            fraction = count / total_files if total_files > 0 else 0.0
            GLib.idle_add(
                self._apply_intermediate_results,
                list(current_results),
                count,
                total_files,
                fraction,
            )
            GLib.idle_add(
                self.log_message,
                f'Progress: {count}/{total_files} files scanned — {detected_count} detection(s) so far.',
            )

        def _with_progress(fn):
            """Wrap a classifier to count files attempted while scanning is active.

            The counter is incremented in a ``finally`` block so that exceptions
            inside ``fn`` still count toward attempted files and don't inflate
            the "skipped" total.
            """
            def wrapper(file_path):
                if not self.is_processing:
                    return
                try:
                    fn(file_path)
                finally:
                    with count_lock:
                        files_processed[0] += 1
                        count = files_processed[0]
                    if count % update_interval == 0:
                        _flush_intermediate(count)
            return wrapper

        try:
            if model_name == constants.MODEL_NUDENET:
                classify_image, classify_video = self.create_nudenet_classifiers(
                    existing_files, threshold_value, threshold_percent, scan_session,
                )
            else:
                classify_image, classify_video = self.create_helloz_nsfw_classifiers(
                    existing_files, threshold_value, threshold_percent, scan_session,
                )

            classify_image = _with_progress(classify_image)
            classify_video = _with_progress(classify_video)

            classify_files_in_folder(
                folder_path,
                classify_image,
                classify_video,
                worker_count=self._get_worker_thread_count(),
                worker_timeout=self._get_worker_thread_timeout(),
            )

            processed = files_processed[0]
            skipped = total_files - processed
            all_results = scan_session.get_results()
            self.detected_results = get_detected_result_dicts(all_results)
            self.last_report_path = report_path
            session_state = self.build_session_state()

            # Write the final definitive report (save thread already drained via finally).
            final_workbook_saved, final_session_saved = save_nudity_report(all_results, report_path, session_state=session_state)
            if not (final_workbook_saved and final_session_saved):
                GLib.idle_add(
                    self.log_message,
                    f'Error: final report not fully saved (workbook_saved={final_workbook_saved}, session_saved={final_session_saved})',
                    'error',
                )
            elapsed = datetime.now() - scan_start_time
            total_seconds = int(elapsed.total_seconds())
            minutes, seconds = divmod(total_seconds, 60)
            elapsed_str = f'{minutes}m {seconds}s' if minutes else f'{seconds}s'
            GLib.idle_add(self.populate_results, self.detected_results)
            # stop_scanning() sets is_processing=False on the UI thread; process_files()
            # runs on a worker thread and never sets is_processing back to True, so if
            # is_processing is False here the user must have clicked Stop.
            was_stopped = not self.is_processing
            if was_stopped:
                GLib.idle_add(
                    self.log_message,
                    f'Scan stopped: {processed}/{total_files} file(s) processed, '
                    f'{len(self.detected_results)} detection(s) — took {elapsed_str}.',
                    'warning',
                )
                if skipped > 0:
                    GLib.idle_add(
                        self.log_message,
                        f'{skipped} file(s) were not scanned (scan stopped early).',
                        'warning',
                    )
            else:
                GLib.idle_add(
                    self.log_message,
                    f'Scan complete: {processed}/{total_files} file(s) processed, '
                    f'{len(self.detected_results)} detection(s) — took {elapsed_str}.',
                    'success',
                )
                if skipped > 0:
                    GLib.idle_add(
                        self.log_message,
                        f'Warning: {skipped} file(s) were skipped, timed out, or encountered errors.',
                        'warning',
                    )
            GLib.idle_add(self.refresh_scan_history)
        except Exception as error:
            GLib.idle_add(self.log_message, f'Error during processing: {error}', 'error')
        finally:
            try:
                self._close_nudenet_worker_pool()
            finally:
                # Always drain and terminate the async save thread before finish_processing
                # so there is no background writer touching report files after the scan ends.
                _save_queue.put(None)
                save_thread.join()
                GLib.idle_add(self.finish_processing)

    def _close_nudenet_worker_pool(self) -> None:
        """Stop NudeNet inference processes after the scan's workers have drained."""
        worker_pool = getattr(self, '_nudenet_worker_pool', None)
        if isinstance(worker_pool, RestartableDetectionPool):
            worker_pool.close()
            self._nudenet_worker_pool = None

    # ------------------------------------------------------------------
    # Progress pulse / fraction
    # ------------------------------------------------------------------

    def _start_progress_pulse(self):
        if self._pulse_source_id is None:
            self._pulse_source_id = GLib.timeout_add(50, self._pulse_tick)

    def _set_scan_total(self, total):
        """Called on the main thread once total supported files is known.
        Switches the progress bar from indeterminate pulse to a real fraction."""
        self._total_files = total

    def _pulse_tick(self):
        if self.is_processing:
            if self._progress_fraction > 0.0:
                # Real fraction available — show determinate progress.
                self.progress_bar.set_fraction(min(self._progress_fraction, 1.0))
            else:
                # Total not yet known — show indeterminate activity.
                self.progress_bar.pulse()
            return True
        self._pulse_source_id = None
        self.progress_bar.set_fraction(0.0)
        return False

    def _apply_intermediate_results(self, results, files_count, total_files, fraction):
        """Update the results view with a mid-scan snapshot (called on the main thread)."""
        if not self.is_processing:
            return

        # Append only the new items to avoid O(n) full rebuild on every flush.
        new_items = results[self._last_populated_count:]
        if new_items:
            self.append_results(new_items, start_index=self._last_populated_count)
            self._last_populated_count = len(results)
            self.detected_results = results

        detected_count = len(results)
        # Update the shared fraction; _pulse_tick will render it on the next tick.
        self._progress_fraction = fraction
        self.summary_label.set_text(
            f'{detected_count} explicit item(s) detected so far — '
            f'{files_count}/{total_files} file(s) scanned. Scan still running...'
            if detected_count else
            f'Scan running... {files_count}/{total_files} file(s) scanned. No detections yet.'
        )

    def finish_processing(self):
        self.is_processing = False
        self.status_label.set_text('Ready')
        self.set_controls_for_processing(False)
        self.update_result_action_state()
        self.open_report_button.set_sensitive(os.path.exists(self.last_report_path))
