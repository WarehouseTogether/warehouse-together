import requests
import logging
from Scheduler.config import get_web_base_url, get_api_headers

_logger = logging.getLogger(__name__)

def make_api_post_request(
    api_path: str,
    task_name_for_logging: str,
    success_return_message_prefix: str,
    timeout: int,
    payload: dict = None
):
    """
    Helper function to make a POST request to a web API endpoint.

    Args:
        api_path (str): The path for the API endpoint (e.g., "/api/orders/allocate_all").
        task_name_for_logging (str): The name of the task for logging purposes (e.g., "Allocate Orders Task").
        success_return_message_prefix (str): Prefix for the successful return message.
        timeout (int): Request timeout in seconds.
        payload (dict, optional): JSON payload for the request. Defaults to an empty dictionary.

    Returns:
        str: A success message if the API call is successful.

    Raises:
        requests.exceptions.HTTPError: If the API returns an HTTP error status.
        requests.exceptions.RequestException: For other request-related errors.
        Exception: For any other unexpected errors.
    """
    if payload is None:
        payload = {}

    web_base_url = get_web_base_url()
    api_url = f"{web_base_url}{api_path}"
    headers = get_api_headers()

    try:
        response = requests.post(api_url, headers=headers, json=payload, timeout=timeout)
        response.raise_for_status()

        try:
            response_data = response.json()
            result_message = response_data.get("message", "No message in response")
        except requests.exceptions.JSONDecodeError:
            result_message = "Response was not valid JSON."
            _logger.warning(
                "[%s] API call to %s returned non-JSON response. Status: %s, Content: %.200s", # Limit content log
                task_name_for_logging,
                api_url,
                response.status_code,
                response.text
            )

        _logger.info(
            "[%s] API call successful to %s: %s - %s",
            task_name_for_logging,
            api_url,
            response.status_code,
            result_message
        )
        return f"{success_return_message_prefix}: {result_message}"

    except requests.exceptions.HTTPError as http_err:
        error_content = http_err.response.text if http_err.response else "No response content"
        _logger.error(
            "[%s] HTTP error calling API endpoint %s: %s - %.500s", # Limit error content log
            task_name_for_logging,
            api_url, http_err, error_content,
            exc_info=True
        )
        raise

    except requests.exceptions.RequestException as req_err:
        _logger.error(
            "[%s] Request error calling API endpoint %s: %s",
            task_name_for_logging,
            api_url, req_err,
            exc_info=True
        )
        raise

    except Exception as e:
        _logger.error(
            "[%s] Unexpected error during API call to %s: %s",
            task_name_for_logging,
            api_url, e,
            exc_info=True
        )
        raise 