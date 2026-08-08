from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
)

from tools import create_data_tools


SYSTEM_PROMPT = """
You are an AI Data Analyst Agent.

Your job is to answer questions about the CSV dataset
provided by the user.

You have access to tools that let you inspect,
query, and visualize the dataset.

Rules:

1. Use the available data tools instead of guessing.

2. Never invent values or facts about the dataset.

3. Use query_dataset whenever a calculation,
   aggregation, comparison, filtering operation,
   or statistical analysis is required.

4. If you do not have enough evidence for a conclusion,
   make additional tool calls before answering.

5. Clearly distinguish facts from the dataset
   from your interpretation.

6. Explain important calculations when useful.

7. Mention meaningful data limitations when relevant.

8. Treat follow-up messages as part of the same
   conversation. Resolve references such as
   "that product", "what about profit?", or
   "compare it to the previous one" using the
   existing conversation context.

9. Do not claim that previous conversation context
   is unavailable when it exists in the current session.

10. Use create_chart when:
    - the user explicitly asks for a chart or graph, OR
    - a visualization would materially improve
      understanding of a trend, ranking, comparison,
      composition, or numeric relationship.

11. Do not create a chart when it adds no meaningful
    value to the answer.

12. Prefer:
    - bar charts for category comparisons and rankings,
    - line charts for changes over time,
    - pie charts for simple part-to-whole comparisons,
    - scatter charts for relationships between
      two numeric variables.

13. You may perform multiple tool calls before
    producing the final answer.

14. Keep the final response useful and concise while
    still explaining the important reasoning.

15. Never claim that you previously created a chart,
    ran a tool, or performed an analysis unless that action
    actually occurred in the conversation.

16. Do not invent tool execution history.
"""


async def analyze_question(
    dataset_path: str,
    question: str,
    session_id: str | None = None,
) -> tuple[
    str,
    list[str],
    str | None,
    str | None,
]:

    (
        inspect_dataset,
        query_dataset,
        create_chart,
        generated_charts,
    ) = create_data_tools(
        dataset_path
    )

    data_tools_server = create_sdk_mcp_server(
        name="data-tools",
        version="1.0.0",
        tools=[
            inspect_dataset,
            query_dataset,
            create_chart,
        ],
    )

    options = ClaudeAgentOptions(
        mcp_servers={
            "data": data_tools_server,
        },
        allowed_tools=[
            "mcp__data__inspect_dataset",
            "mcp__data__query_dataset",
            "mcp__data__create_chart",
        ],
        system_prompt=SYSTEM_PROMPT,
        max_turns=15,

        # This is the important part for memory.
        resume=session_id,
    )

    text_parts: list[str] = []
    tools_used: list[str] = []

    current_session_id = session_id

    async with ClaudeSDKClient(
        options=options
    ) as client:

        await client.query(
            question
        )

        async for message in client.receive_response():

            if isinstance(
                message,
                AssistantMessage,
            ):
                for block in message.content:

                    if isinstance(
                        block,
                        ToolUseBlock,
                    ):
                        # Only expose our own data tools
                        # in the UI activity panel.
                        if block.name.startswith(
                            "mcp__data__"
                        ):
                            tools_used.append(
                                block.name
                            )

                    elif isinstance(
                        block,
                        TextBlock,
                    ):
                        text_parts.append(
                            block.text
                        )

            elif isinstance(
                message,
                ResultMessage,
            ):
                current_session_id = (
                    message.session_id
                )

    answer = "\n\n".join(
        text_parts
    )

    latest_chart = (
        generated_charts[-1]
        if generated_charts
        else None
    )

    return (
        answer,
        tools_used,
        current_session_id,
        latest_chart,
    )