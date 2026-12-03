import ollama
from config import MODEL, MAX_STEPS
from tools import ALL_TOOLS, TOOL_MAP
from .prompts import SYSTEM_PROMPT

class Agent:
    def __init__(self, model: str = MODEL):
        self.model = model
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    def run(self, user_input: str, on_token=None, on_tool=None, confirm_tool=None) -> str:
        self.messages.append({"role": "user", "content": user_input})

        for _ in range(MAX_STEPS):
            stream = ollama.chat(
                model=self.model,
                messages=self.messages,
                tools=ALL_TOOLS,
                stream=True,
                options={"num_ctx": 16384},
            )

            content_parts = []
            tool_calls = []

            for chunk in stream:
                msg = chunk.message
                if msg.content:
                    content_parts.append(msg.content)
                    if on_token:
                        on_token(msg.content)
                if msg.tool_calls:
                    tool_calls.extend(msg.tool_calls)

            full_content = "".join(content_parts)
            assistant_msg = {"role": "assistant", "content": full_content}
            if tool_calls:
                assistant_msg["tool_calls"] = tool_calls
            self.messages.append(assistant_msg)

            if not tool_calls:
                return full_content or "(Model không trả về nội dung — thử gõ /clear để làm mới context)"

            for call in tool_calls:
                name = call.function.name
                args = call.function.arguments or {}
                if confirm_tool and not confirm_tool(name, args):
                    result = "Error: user denied permission to run this tool."
                else:
                    result = self._run_tool(call)
                if on_tool:
                    on_tool(name, args, result)
                self.messages.append({
                    "role": "tool",
                    "tool_name": name,
                    "content": result,
                })

        return "Stopped: too many steps."

    def compact(self) -> str:
        """Summarize older messages to free up context window."""
        if len(self.messages) <= 6:
            return "Context còn ngắn, chưa cần nén."

        # Find a clean split point starting at a user message near the last 4 messages
        split_idx = max(1, len(self.messages) - 4)
        while split_idx > 1 and self.messages[split_idx].get("role") != "user":
            split_idx -= 1
        if split_idx <= 1:
            return "Chưa đủ lượt hội thoại hoàn chỉnh để nén."

        older = self.messages[1:split_idx]
        text_log = "\n".join(
            f"{m.get('role')}: {str(m.get('content', ''))[:500]}"
            for m in older
        )
        res = ollama.chat(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": f"Tóm tắt ngắn gọn các thông tin quan trọng, file đã sửa và quyết định chính từ đoạn hội thoại sau:\n\n{text_log}",
                }
            ],
            options={"num_ctx": 16384},
        )
        summary = res.message.content or "(tóm tắt trống)"
        self.messages = [
            self.messages[0],
            {"role": "assistant", "content": f"[Tóm tắt hội thoại trước]:\n{summary}"},
            *self.messages[split_idx:],
        ]
        return f"Đã nén {len(older)} tin nhắn cũ thành bản tóm tắt."

    def _run_tool(self, call) -> str:
        fn = TOOL_MAP.get(call.function.name)
        if fn is None:
            return f"Error: unknown tool {call.function.name}"
        try:
            return str(fn(**(call.function.arguments or {})))
        except Exception as e:
            return f"Error: {e}"  # the model can read the error and retry
