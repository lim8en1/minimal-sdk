"""Answering the agent's questions from code (the ask_user tool).

    uv run python examples/05_ask_user.py
"""

from __future__ import annotations

import asyncio

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AgentDefinition, AssistantMessage, PromptAnswer, query

questions: list[str] = []


def on_prompt(prompt) -> PromptAnswer | None:
    """Pick the option whose label mentions Thursday, as a human might."""
    if prompt.kind != "ask":
        return None  # a prompt kind this program doesn't know: "no human here"
    answers = []
    for question in prompt.payload["questions"]:
        questions.append(question["question"])
        labels = [option["label"] for option in question["options"]]
        choice = next((label for label in labels if "thu" in label.lower()), labels[0])
        answers.append({"selected": [choice]})
    return PromptAnswer({"answers": answers})


async def main() -> None:
    args = parse_args(__doc__)
    agent = AgentDefinition(
        prompt="Before scheduling anything, ask the user which day they prefer with the "
               "ask_user tool (offer Monday, Thursday and Friday), then confirm their choice.",
        tools=["ask_user"])
    with Sandbox() as project:
        reply = ""
        async for message in query("Schedule the deploy for me.",
                                   options(args, project, agent=agent, on_prompt=on_prompt)):
            show(message)
            if isinstance(message, AssistantMessage):
                reply += message.text
        expect(bool(questions), f"the agent asked: {questions}")
        expect("thursday" in reply.lower(), "the agent used the answer")


if __name__ == "__main__":
    asyncio.run(main())
