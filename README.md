# ComfyUI Webhook Callback（中英双语 / Bilingual）

## 中文说明

### 这是什么？

这是一个 ComfyUI 的小插件：当一次任务（prompt）跑完以后，它会把“结果”和“成功/失败状态”用 HTTP POST 的方式发到你指定的回调地址（Webhook）。

你可以把它想象成“外卖到了给你发短信”：ComfyUI 跑图结束后，会自动通知你的服务器。

### 它能做什么？

- 任务成功：回调里会带上 ComfyUI 的 history 结果（也就是 API 返回的那份结果）。
- 任务失败：回调里会带上错误类型、错误信息、traceback（便于你排查）。
- 任务被取消：回调里会告诉你 canceled。
- 自动重试：回调失败会最多重试 3 次。

### 安装方式

1. 把整个文件夹 `ComfyUI-Webhook-Callback` 放到你的 ComfyUI 目录下：

   `ComfyUI/custom_nodes/ComfyUI-Webhook-Callback`

2. 重启 ComfyUI。

这个插件不需要在工作流里添加节点；它会在 ComfyUI 启动时自动生效。

### 使用方式（最重要）

你需要在“提交 prompt 的请求”里，给 `extra_data` 塞三个可选字段：

- `callback_url`：你的回调地址，必须是 `http://` 或 `https://` 开头
- `callback_headers`：可选，自定义请求头（例如放 Token）
- `callback_context`：可选，你想原样带回来的上下文（例如用户 id、订单号）

下面是一个“最小可用”的示例（请按你的 ComfyUI API 地址调整）：

```json
{
  "prompt": { "你的工作流 JSON": "..." },
  "extra_data": {
    "callback_url": "https://example.com/comfyui/callback",
    "callback_headers": {
      "Authorization": "Bearer <YOUR_TOKEN>"
    },
    "callback_context": {
      "user_id": "u_123",
      "job_id": "job_456"
    }
  }
}
```

### 回调会收到什么数据？

回调请求使用 `POST`，`Content-Type: application/json`，大致长这样（字段会尽量保持稳定，但以实际返回为准）：

```json
{
  "prompt_id": "xxxx",
  "status": "success",
  "msg": "success",
  "completed": true,
  "result": { "outputs": {}, "meta": {} },
  "context": { "user_id": "u_123", "job_id": "job_456" },
  "timestamp": 1710000000000,
  "callback_attempt": 1,
  "callback_max_attempts": 3
}
```

`status` 可能的值：

- `success`：执行完成且成功
- `canceled`：执行被中断/取消
- `error`：执行失败或发生异常

### 安全小提醒（强烈建议）

- 不要把密钥放在 `callback_url` 的 query 里（例如 `?token=...`），更推荐放在 `callback_headers` 里。
- 你的回调接口建议自己做一次校验（例如校验 Token），避免被别人伪造请求。

---

## English

### What is this?

This is a tiny ComfyUI plugin. When a prompt finishes, it sends an HTTP POST (webhook) to your callback URL with the execution result and status.

Think of it like a “delivery notification”: once ComfyUI is done, your server gets notified automatically.

### What can it do?

- On success: sends the ComfyUI history result (similar to what the API returns).
- On failure: includes exception type/message/traceback for debugging.
- On cancel: reports `canceled`.
- Retries: up to 3 attempts if the callback fails.

### Installation

1. Put the folder `ComfyUI-Webhook-Callback` into:

   `ComfyUI/custom_nodes/ComfyUI-Webhook-Callback`

2. Restart ComfyUI.

This plugin does not add workflow nodes. It patches ComfyUI at startup and works automatically.

### Usage (most important)

When you submit a prompt request, pass these optional fields in `extra_data`:

- `callback_url`: your webhook URL, must start with `http://` or `https://`
- `callback_headers`: optional custom headers (e.g. auth token)
- `callback_context`: optional context that will be echoed back to you

Minimal example:

```json
{
  "prompt": { "your workflow JSON": "..." },
  "extra_data": {
    "callback_url": "https://example.com/comfyui/callback",
    "callback_headers": {
      "Authorization": "Bearer <YOUR_TOKEN>"
    },
    "callback_context": {
      "user_id": "u_123",
      "job_id": "job_456"
    }
  }
}
```

### Callback payload

The webhook is a `POST` with `Content-Type: application/json`, roughly like:

```json
{
  "prompt_id": "xxxx",
  "status": "success",
  "msg": "success",
  "completed": true,
  "result": { "outputs": {}, "meta": {} },
  "context": { "user_id": "u_123", "job_id": "job_456" },
  "timestamp": 1710000000000,
  "callback_attempt": 1,
  "callback_max_attempts": 3
}
```

Possible `status` values:

- `success`
- `canceled`
- `error`

### Security tips (recommended)

- Don’t put secrets into `callback_url` query params (like `?token=...`). Prefer `callback_headers`.
- Protect your callback endpoint (e.g. verify a shared token) to prevent spoofed requests.

