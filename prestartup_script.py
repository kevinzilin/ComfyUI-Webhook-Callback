import asyncio
import copy
import logging
import time
import traceback
import urllib.parse

import aiohttp

import execution


_PATCH_FLAG = "_comfyui_webhook_callback_patched"
_PATCH_EXECUTE_FLAG = "_comfyui_webhook_callback_execute_patched"


async def _post_json_with_retries(callback_url: str, payload: dict, headers: dict | None):
    callback_url = callback_url.strip()
    if not callback_url:
        return
    if not (callback_url.startswith("http://") or callback_url.startswith("https://")):
        return

    url_for_log = callback_url
    try:
        parsed = urllib.parse.urlsplit(callback_url)
        if parsed.scheme and parsed.netloc:
            url_for_log = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    except Exception:
        pass

    request_headers: dict[str, str] = {}
    if isinstance(headers, dict):
        for k, v in headers.items():
            if not isinstance(k, str):
                continue
            if isinstance(v, (str, int, float, bool)):
                request_headers[k] = str(v)

    timeout = aiohttp.ClientTimeout(total=180)
    max_attempts = 3

    async with aiohttp.ClientSession(timeout=timeout) as session:
        logging.info(f"[Webhook] POST start url={url_for_log}")
        for attempt_index in range(max_attempts):
            try:
                logging.info(f"[Webhook] POST attempt={attempt_index + 1}/{max_attempts} url={url_for_log}")
                attempt_payload = copy.deepcopy(payload) if isinstance(payload, dict) else {}
                attempt_no = attempt_index + 1
                attempt_payload["callback_attempt"] = attempt_no
                attempt_payload["callback_max_attempts"] = max_attempts

                ctx = attempt_payload.get("context")
                if not isinstance(ctx, dict):
                    ctx = {}
                    attempt_payload["context"] = ctx
                ctx["callback_attempt"] = attempt_no
                ctx["callback_max_attempts"] = max_attempts
                async with session.post(
                    callback_url,
                    json=attempt_payload,
                    headers=request_headers if request_headers else None,
                ) as resp:
                    if 200 <= resp.status < 300:
                        logging.info(f"[Webhook] POST success status={resp.status} url={url_for_log}")
                        return
                    resp_text = await resp.text()
                    logging.warning(
                        f"[Webhook] POST non-2xx status={resp.status} url={url_for_log} body={resp_text[:300]}"
                    )
            except Exception:
                if attempt_index >= max_attempts - 1:
                    logging.warning(f"[Webhook] Failed to POST callback to {url_for_log}", exc_info=True)
                    return
                await asyncio.sleep(1 + attempt_index)


def _install_task_done_hook():
    if getattr(execution.PromptQueue, _PATCH_FLAG, False):
        return

    original_task_done = execution.PromptQueue.task_done

    def _derive_callback_status(status):
        if status is None:
            return "error"
        if getattr(status, "completed", False):
            return "success"
        messages = getattr(status, "messages", None)
        if isinstance(messages, list):
            for msg in messages:
                if not isinstance(msg, (list, tuple)) or len(msg) < 1:
                    continue
                event = msg[0]
                if event == "execution_interrupted":
                    return "canceled"
        return "error"

    def _derive_callback_msg(status, callback_status):
        if callback_status == "success":
            return "success"
        if callback_status == "canceled":
            return "canceled"
        if status is None:
            return "error"
        messages = getattr(status, "messages", None)
        if not isinstance(messages, list):
            return "error"
        for msg in reversed(messages):
            if not isinstance(msg, (list, tuple)) or len(msg) < 2:
                continue
            event = msg[0]
            data = msg[1]
            if event not in ("execution_error", "execution_exception"):
                continue
            if not isinstance(data, dict):
                continue
            exception_type = data.get("exception_type")
            exception_message = data.get("exception_message")
            if isinstance(exception_type, str) and exception_type.strip() and isinstance(exception_message, str) and exception_message.strip():
                return f"{exception_type}: {exception_message}"[:800]
            if isinstance(exception_message, str) and exception_message.strip():
                return exception_message[:800]
            if isinstance(exception_type, str) and exception_type.strip():
                return exception_type[:800]
        return "error"

    def patched_task_done(self, item_id, history_result, status, process_item=None):
        prompt_snapshot = None
        try:
            with self.mutex:
                original_prompt = self.currently_running.get(item_id)
                if original_prompt is not None:
                    prompt_snapshot = copy.deepcopy(original_prompt)
        except Exception:
            prompt_snapshot = None

        original_task_done(self, item_id, history_result, status, process_item=process_item)

        if prompt_snapshot is None:
            return

        try:
            extra_data = prompt_snapshot[3]
            callback_url = extra_data.get("callback_url")
            callback_headers = extra_data.get("callback_headers")
            callback_context = extra_data.get("callback_context")
            if not isinstance(callback_url, str) or not callback_url.strip():
                return

            prompt_id = prompt_snapshot[1]

            server_instance = getattr(self, "server", None)
            loop = getattr(server_instance, "loop", None)
            if loop is None:
                return
            callback_status = _derive_callback_status(status)
            callback_msg = _derive_callback_msg(status, callback_status)

            payload = {
                "prompt_id": prompt_id,
                "status": callback_status,
                "msg": callback_msg,
                "completed": bool(getattr(status, "completed", False)),
                "result": history_result,
                "context": callback_context,
                "timestamp": int(time.time() * 1000),
            }

            logging.info(
                f"[Webhook] schedule prompt_id={prompt_id} status={payload.get('status')} url={callback_url.strip()}"
            )
            loop.call_soon_threadsafe(
                asyncio.create_task,
                _post_json_with_retries(
                    callback_url=callback_url,
                    payload=payload,
                    headers=callback_headers if isinstance(callback_headers, dict) else None,
                ),
            )
        except Exception:
            logging.warning("[Webhook] Failed to schedule callback", exc_info=True)

    execution.PromptQueue.task_done = patched_task_done
    setattr(execution.PromptQueue, _PATCH_FLAG, True)


def _install_prompt_executor_hook():
    if getattr(execution.PromptExecutor, _PATCH_EXECUTE_FLAG, False):
        return

    original_execute = execution.PromptExecutor.execute

    def patched_execute(self, prompt, prompt_id, extra_data={}, execute_outputs=[]):
        try:
            return original_execute(self, prompt, prompt_id, extra_data, execute_outputs)
        except Exception as e:
            try:
                callback_url = None
                callback_context = None
                if isinstance(extra_data, dict):
                    callback_url = extra_data.get("callback_url")
                    callback_context = extra_data.get("callback_context")
                logging.warning(
                    f"[Webhook] execution exception prompt_id={prompt_id} type={type(e).__name__} url={str(callback_url).strip() if isinstance(callback_url, str) else ''}"
                )
                _ = callback_context
            except Exception:
                pass
            try:
                self.success = False
            except Exception:
                pass

            try:
                if not hasattr(self, "status_messages") or self.status_messages is None:
                    self.status_messages = []
                self.status_messages.append(
                    (
                        "execution_exception",
                        {
                            "prompt_id": prompt_id,
                            "exception_type": type(e).__name__,
                            "exception_message": str(e),
                            "traceback": traceback.format_exc(),
                            "timestamp": int(time.time() * 1000),
                        },
                    )
                )
            except Exception:
                pass

            try:
                self.history_result = {
                    "outputs": {},
                    "meta": {},
                    "exception": {
                        "prompt_id": prompt_id,
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                        "traceback": traceback.format_exc(),
                    },
                }
            except Exception:
                self.history_result = {"outputs": {}, "meta": {}}

            try:
                self.reset()
            except Exception:
                pass

            return None

    execution.PromptExecutor.execute = patched_execute
    setattr(execution.PromptExecutor, _PATCH_EXECUTE_FLAG, True)


_install_task_done_hook()
_install_prompt_executor_hook()
