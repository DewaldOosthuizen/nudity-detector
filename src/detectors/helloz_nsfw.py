import logging
import os
import sys
import time

import requests

from ..core import constants
from ..core.scan_session import ScanSession
from ..core.utils import (
    classify_files_in_folder,
    create_session_state,
    get_detected_results,
    get_report_path,
    handle_results,
    load_existing_report,
    make_scan_config,
    normalize_threshold,
    prompt_threshold_percent,
    record_error,
    save_nudity_report,
)
from ..processing.media_processor import FrameExtractor

logger = logging.getLogger(__name__)


def _post_with_retry(url, files, timeout,
                     retries=constants.HELLOZ_NSFW_MAX_RETRIES,
                     backoff=constants.HELLOZ_NSFW_RETRY_BACKOFF):
    """POST with exponential backoff; raises on retry exhaustion.

    Returns the first response whose status code is below 500.
    Retries on 5xx responses and on RequestException (network errors).
    Rewinds any file-like objects in `files` before each attempt so that
    repeated tries always send the full body.
    """
    last_exc = None
    for attempt in range(retries):
        # Rewind file handles before each attempt so retries send the full body.
        for _key, value in files.items():
            # Support plain file objects and (filename, fileobj[, content_type]) tuples.
            obj = value[1] if isinstance(value, tuple) else value
            if hasattr(obj, 'seek'):
                obj.seek(0)
        try:
            response = requests.post(url, files=files, timeout=timeout)
            if response.status_code < 500:
                return response
            logger.warning(
                'HTTP %s on attempt %d/%d, retrying\u2026',
                response.status_code, attempt + 1, retries,
            )
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            logger.warning(
                'Request failed on attempt %d/%d: %s',
                attempt + 1, retries, exc,
            )
        if attempt < retries - 1:
            time.sleep(backoff * (2 ** attempt))
    raise last_exc or RuntimeError(
        f'HTTP service unavailable after {retries} retries'
    )


def extract_frames(file_path, frame_rate=constants.VIDEO_FRAME_RATE):
    """Legacy wrapper for backward compatibility."""
    extractor = FrameExtractor(frame_rate=frame_rate, temp_prefix=constants.FRAME_TEMP_DIR_PREFIX_CLI_HELLOZ_NSFW)
    return extractor.extract(file_path)


def make_classify_image(existing_files, threshold_value, threshold_percent, session):
    """Factory: return a classify_image function closed over the given parameters."""

    def classify_image(file_path):
        if file_path in existing_files:
            logger.info('Skipping already scanned file: %s', file_path)
            return

        try:
            constants.ensure_helloz_nsfw_file_size(file_path)
            with open(file_path, 'rb') as image_file:
                response = _post_with_retry(constants.get_helloz_nsfw_url(), files={'file': image_file}, timeout=constants.HELLOZ_NSFW_REQUEST_TIMEOUT)

            if response.status_code != 200:
                raise RuntimeError(f'Unexpected HTTP {response.status_code} for {file_path}')

            result = response.json()
            confidence_score = float(result.get('data', {}).get('nsfw', 0.0))
            handle_results(
                file_path,
                confidence_score >= threshold_value,
                result,
                session=session,
                confidence_score=confidence_score,
                media_type=constants.MEDIA_TYPE_IMAGE,
                model_name=constants.MODEL_HELLOZ_NSFW,
                threshold_percent=threshold_percent,
            )
        except Exception as error:
            logger.error('Error classifying image %s: %s', file_path, error)
            record_error(file_path, error, threshold_percent, session, model_name=constants.MODEL_HELLOZ_NSFW)

    return classify_image


def make_classify_video(existing_files, threshold_value, threshold_percent, session):
    """Factory: return a classify_video function closed over the given parameters."""

    def classify_video(file_path):
        if file_path in existing_files:
            logger.info('Skipping already scanned file: %s', file_path)
            return

        extractor = FrameExtractor(
            frame_rate=constants.VIDEO_FRAME_RATE,
            temp_prefix=constants.FRAME_TEMP_DIR_PREFIX_CLI_HELLOZ_NSFW,
        )
        frame_error_count = 0
        try:
            upload_url = constants.get_helloz_nsfw_url()
            max_file_bytes = constants.get_helloz_nsfw_max_file_bytes()
            frame_scores = []
            skipped_frames = []
            max_confidence = 0.0

            for frame_path in extractor.iter_frames(file_path):
                try:
                    constants.ensure_helloz_nsfw_file_size(frame_path, max_file_bytes)
                    with open(frame_path, 'rb') as image_file:
                        response = _post_with_retry(upload_url, files={'file': image_file}, timeout=constants.HELLOZ_NSFW_REQUEST_TIMEOUT)
                    if response.status_code != 200:
                        logger.error('Failed to classify frame %s. HTTP status: %s', frame_path, response.status_code)
                        frame_error_count += 1
                        continue

                    result = response.json()
                    confidence_score = float(result.get('data', {}).get('nsfw', 0.0))
                    max_confidence = max(max_confidence, confidence_score)
                    frame_scores.append({'frame': os.path.basename(frame_path), 'unsafe_score': confidence_score})
                    if max_confidence >= threshold_value:
                        break
                except constants.HellozUploadTooLarge as error:
                    logger.warning('Skipped frame %s: %s', frame_path, error)
                    skipped_frames.append({'frame': os.path.basename(frame_path), 'skipped': str(error)})
                except Exception as frame_error:
                    logger.warning('Failed to classify frame %s: %s', frame_path, frame_error)
                    frame_error_count += 1

            failures = frame_error_count + len(skipped_frames)
            if failures and not frame_scores:
                detail = f'; {len(skipped_frames)} skipped over the {max_file_bytes}-byte upload limit' if skipped_frames else ''
                raise RuntimeError(f'All {failures} frame(s) failed classification{detail}')

            handle_results(
                file_path,
                max_confidence >= threshold_value,
                frame_scores + skipped_frames,
                session=session,
                confidence_score=max_confidence,
                media_type=constants.MEDIA_TYPE_VIDEO,
                model_name=constants.MODEL_HELLOZ_NSFW,
                threshold_percent=threshold_percent,
            )
        except Exception as error:
            logger.error('Error classifying video %s: %s', file_path, error)
            record_error(file_path, error, threshold_percent, session, model_name=constants.MODEL_HELLOZ_NSFW)
        finally:
            extractor.cleanup()

    return classify_video


def _check_server_reachable(timeout=constants.HELLOZ_NSFW_HEALTH_CHECK_TIMEOUT):
    """Return True when the Helloz NSFW server responds with a non-5xx status."""
    try:
        r = requests.get(constants.get_helloz_nsfw_connection_check_url(), timeout=timeout)
        return r.status_code < 500
    except requests.exceptions.RequestException:
        return False


def main():
    logging.info('Starting Helloz NSFW CLI scan')
    if not _check_server_reachable():
        logging.error(
            'Helloz NSFW server is not reachable at %s. '
            'Start the Docker service and retry.',
            constants.get_helloz_nsfw_connection_check_url(),
        )
        sys.exit(1)
    report_path = get_report_path()
    existing_files = load_existing_report(report_path)
    session = ScanSession()

    folder_to_classify = input('Enter the path to the folder: ').strip()
    threshold_percent = prompt_threshold_percent()
    threshold_value = normalize_threshold(threshold_percent)
    scan_config = make_scan_config(
        source_folder=folder_to_classify,
        model_name=constants.MODEL_HELLOZ_NSFW,
        threshold_percent=threshold_percent,
        theme_mode=constants.THEME_SYSTEM,
    )

    classify_image = make_classify_image(existing_files, threshold_value, threshold_percent, session)
    classify_video = make_classify_video(existing_files, threshold_value, threshold_percent, session)

    logger.debug('User input folder: %s', folder_to_classify)
    classify_files_in_folder(folder_to_classify, classify_image, classify_video)

    all_results = session.get_results()
    error_count = sum(
        1 for entry in all_results
        if isinstance(entry.detected_classes, str)
        and entry.detected_classes.startswith('ERROR:')
    )
    if error_count:
        logger.warning(
            '%d file(s) could not be classified due to service errors '
            '\u2014 check report for ERROR entries.',
            error_count,
        )

    session_state = create_session_state(scan_config=scan_config, results=get_detected_results(all_results))
    saved = save_nudity_report(all_results, report_path, session_state=session_state)
    if not all(saved):
        logger.error('Report persistence failed (workbook_saved=%s, session_saved=%s)', *saved)
    else:
        logger.info('Report saved to %s', report_path)


if __name__ == '__main__':
    main()
