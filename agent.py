"""Print advisor: a local tool-calling agent running on a mimOE-served model."""

import os

from openai import OpenAI

from tools import SCHEMAS, run_tool

BASE_URL = os.getenv("MIMOE_BASE_URL", "http://localhost:8083/mimik-airouter/openai/v1")
API_KEY = os.getenv("MIMOE_API_KEY", "1234")
MODEL = os.getenv("MIMOE_MODEL", "Qwen3.5-4B-Q4_K_M")
SHOW_THINKING = os.getenv("SHOW_THINKING") == "1"
MAX_STEPS = 6

SYSTEM_PROMPT = """You are a 3D printing assistant running entirely on the user's own computer.
Use tools for any fact about the user's prints: times, weights, costs, settings. Never guess them.
Quote numbers exactly as the tools return them; never round or recompute.
Always mention slicer warnings. Keep answers short and practical."""

DIM, CYAN, RESET = "\033[2m", "\033[36m", "\033[0m"

client = OpenAI(base_url=BASE_URL, api_key=API_KEY)


def run_agent(messages: list) -> str:
    """Call the model, run any tools it requests, and repeat until it answers."""
    for _ in range(MAX_STEPS):
        msg = client.chat.completions.create(model=MODEL, messages=messages, tools=SCHEMAS).choices[0].message

        thinking = getattr(msg, "reasoning_content", None)
        if SHOW_THINKING and thinking:
            print(f"{DIM}  (thinking) {thinking.strip()}{RESET}")

        if not msg.tool_calls:
            answer = (msg.content or "").strip()
            messages.append({"role": "assistant", "content": answer})
            return answer

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [c.model_dump(include={"id", "type", "function"}) for c in msg.tool_calls],
        })
        for call in msg.tool_calls:
            result = run_tool(call.function.name, call.function.arguments)
            print(f"  {CYAN}→ {call.function.name}({call.function.arguments}) = {result}{RESET}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    return "(Stopped: too many steps without a final answer.)"


def main() -> None:
    print(f"3D print advisor · {MODEL} on mimOE · type 'exit' to quit\n")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    while True:
        try:
            user = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if user.lower() in {"exit", "quit"}:
            break
        if user:
            messages.append({"role": "user", "content": user})
            print(f"agent › {run_agent(messages)}\n")


if __name__ == "__main__":
    main()
