from pathlib import Path

import gradio as gr
import pandas as pd
from dotenv import load_dotenv

from agent import analyze_question


load_dotenv()


CSS = """
.gradio-container {
    max-width: 1400px !important;
    margin: 0 auto !important;
}

.hero {
    padding: 28px 30px;
    border-radius: 18px;
    margin-bottom: 20px;
    background: linear-gradient(
        135deg,
        #111827 0%,
        #1f2937 55%,
        #312e81 100%
    );
}

.hero h1 {
    margin: 0 !important;
    font-size: 30px !important;
    font-weight: 700 !important;
    color: white !important;
}

.hero p {
    margin-top: 8px !important;
    margin-bottom: 0 !important;
    color: #e5e7eb !important;
    font-size: 16px !important;
}

.badges {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 16px;
}

.badge {
    padding: 5px 10px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.14);
    color: white !important;
    font-size: 12px;
}

.tool-box {
    padding: 12px;
    border-radius: 10px;
}
"""


def hidden_dataframe():
    return gr.Dataframe(
        value=None,
        visible=False,
        interactive=False,
    )


def hidden_chart():
    return gr.Image(
        value=None,
        visible=False,
        interactive=False,
    )


def load_dataset(
    file_path: str | None,
):
    """
    Load a new dataset and reset the conversation.
    """

    if not file_path:
        return (
            "### No dataset loaded",
            hidden_dataframe(),
            [],
            "No analysis yet.",
            None,
            hidden_chart(),
        )

    path = Path(file_path)

    if path.suffix.lower() != ".csv":
        return (
            "❌ Please upload a CSV file.",
            hidden_dataframe(),
            [],
            "No analysis yet.",
            None,
            hidden_chart(),
        )

    try:
        df = pd.read_csv(path)

        status = (
            f"### ✅ Dataset loaded\n"
            f"**{path.name}**  \n"
            f"{len(df):,} rows × "
            f"{len(df.columns)} columns"
        )

        preview = df.head(8)

        return (
            status,
            gr.Dataframe(
                value=preview,
                visible=True,
                interactive=False,
                wrap=True,
            ),
            [],
            "Ready for analysis.",
            None,
            hidden_chart(),
        )

    except Exception as exc:
        return (
            f"❌ Could not read CSV: `{exc}`",
            hidden_dataframe(),
            [],
            "No analysis yet.",
            None,
            hidden_chart(),
        )


def add_user_message(
    message: str,
    history: list[dict] | None,
):
    history = history or []

    message = message.strip()

    if not message:
        return (
            history,
            "",
            "",
        )

    history.append(
        {
            "role": "user",
            "content": message,
        }
    )

    return (
        history,
        "",
        message,
    )


async def respond(
    history: list[dict],
    dataset_path: str | None,
    question: str,
    session_id: str | None,
):
    """
    Send the user's question to the Claude Agent.
    """

    if not question:
        return (
            history,
            "No analysis yet.",
            session_id,
            hidden_chart(),
        )

    if not dataset_path:
        history.append(
            {
                "role": "assistant",
                "content": (
                    "Please upload a CSV dataset "
                    "before asking a question."
                ),
            }
        )

        return (
            history,
            "⚠️ No dataset loaded.",
            session_id,
            hidden_chart(),
        )

    try:
        (
            answer,
            tools_used,
            new_session_id,
            chart_path,
        ) = await analyze_question(
            dataset_path=dataset_path,
            question=question,
            session_id=session_id,
        )

        history.append(
            {
                "role": "assistant",
                "content": answer,
            }
        )

        if tools_used:
            readable_tools = [
                tool_name.replace(
                    "mcp__data__",
                    "",
                )
                for tool_name
                in tools_used
            ]

            activity = (
                "### 🔧 Agent activity\n\n"
                + " → ".join(
                    f"`{name}`"
                    for name
                    in readable_tools
                )
            )

        else:
            activity = (
                "### 🔧 Agent activity\n\n"
                "No data tools were needed."
            )

        if chart_path:
            chart_component = gr.Image(
                value=chart_path,
                visible=True,
                interactive=False,
            )

        else:
            chart_component = (
                hidden_chart()
            )

        return (
            history,
            activity,
            new_session_id,
            chart_component,
        )

    except Exception as exc:
        history.append(
            {
                "role": "assistant",
                "content": (
                    "I couldn't complete the analysis. "
                    f"Error: `{exc}`"
                ),
            }
        )

        return (
            history,
            "❌ Agent execution failed.",
            session_id,
            hidden_chart(),
        )


def clear_chat():
    """
    Reset both the visible chat and Claude session memory.
    """

    return (
        [],
        "No analysis yet.",
        None,
        hidden_chart(),
    )


with gr.Blocks(
    title="AI Data Analyst Agent",
) as demo:

    gr.HTML(
        """
        <div class="hero">
            <h1>AI Data Analyst Agent</h1>

            <p>
                Upload a CSV and ask questions about your data
                in natural language.
            </p>

            <div class="badges">
                <span class="badge">Claude Agent SDK</span>
                <span class="badge">MCP Tools</span>
                <span class="badge">Conversation Memory</span>
                <span class="badge">Pandas</span>
                <span class="badge">DuckDB</span>
                <span class="badge">Gradio</span>
            </div>
        </div>
        """
    )

    pending_question = gr.State("")

    # Stores Claude's actual Agent SDK session ID.
    session_id_state = gr.State(None)

    with gr.Row():

        # -----------------------
        # LEFT SIDE
        # -----------------------

        with gr.Column(
            scale=1,
            min_width=320,
        ):

            gr.Markdown(
                "## Dataset"
            )

            dataset_file = gr.File(
                label="Upload CSV",
                file_types=[".csv"],
                file_count="single",
                type="filepath",
            )

            dataset_status = gr.Markdown(
                "### No dataset loaded"
            )

            with gr.Accordion(
                "Dataset preview",
                open=True,
            ):
                dataset_preview = gr.Dataframe(
                    value=None,
                    interactive=False,
                    wrap=True,
                    visible=False,
                )

            gr.Markdown(
                "## Agent activity"
            )

            tool_activity = gr.Markdown(
                "No analysis yet.",
                elem_classes=[
                    "tool-box"
                ],
            )

            gr.Markdown(
                "## Visualization"
            )

            chart_output = gr.Image(
                label="Agent-generated chart",
                visible=False,
                interactive=False,
            )

        # -----------------------
        # RIGHT SIDE
        # -----------------------

        with gr.Column(
            scale=2,
            min_width=600,
        ):

            chatbot = gr.Chatbot(
                label="Data Analyst",
                height=560,
                placeholder=(
                    "Upload a CSV and ask "
                    "your first question."
                ),
            )

            with gr.Row():

                question = gr.Textbox(
                    placeholder=(
                        "Ask anything about "
                        "the dataset..."
                    ),
                    show_label=False,
                    lines=1,
                    scale=8,
                )

                send_button = gr.Button(
                    "Analyze",
                    variant="primary",
                    scale=1,
                )

            gr.Examples(
                examples=[
                    [
                        "What are the three most "
                        "interesting insights "
                        "in this dataset?"
                    ],
                    [
                        "Which category performs "
                        "best and why?"
                    ],
                    [
                        "Are there any unusual "
                        "patterns or outliers?"
                    ],
                    [
                        "How has performance "
                        "changed over time?"
                    ],
                    [
                        "Create a bar chart "
                        "comparing revenue "
                        "by product."
                    ],
                ],
                inputs=question,
            )

            clear_button = gr.Button(
                "Clear conversation"
            )

    # --------------------------------
    # Upload a new dataset
    # --------------------------------

    dataset_file.change(
        fn=load_dataset,
        inputs=dataset_file,
        outputs=[
            dataset_status,
            dataset_preview,
            chatbot,
            tool_activity,
            session_id_state,
            chart_output,
        ],
    )

    # --------------------------------
    # Submit with Enter
    # --------------------------------

    submit_event = question.submit(
        fn=add_user_message,
        inputs=[
            question,
            chatbot,
        ],
        outputs=[
            chatbot,
            question,
            pending_question,
        ],
        queue=False,
    )

    submit_event.then(
        fn=respond,
        inputs=[
            chatbot,
            dataset_file,
            pending_question,
            session_id_state,
        ],
        outputs=[
            chatbot,
            tool_activity,
            session_id_state,
            chart_output,
        ],
    )

    # --------------------------------
    # Submit with Analyze button
    # --------------------------------

    click_event = send_button.click(
        fn=add_user_message,
        inputs=[
            question,
            chatbot,
        ],
        outputs=[
            chatbot,
            question,
            pending_question,
        ],
        queue=False,
    )

    click_event.then(
        fn=respond,
        inputs=[
            chatbot,
            dataset_file,
            pending_question,
            session_id_state,
        ],
        outputs=[
            chatbot,
            tool_activity,
            session_id_state,
            chart_output,
        ],
    )

    # --------------------------------
    # Clear conversation
    # --------------------------------

    clear_button.click(
        fn=clear_chat,
        outputs=[
            chatbot,
            tool_activity,
            session_id_state,
            chart_output,
        ],
    )


if __name__ == "__main__":
    demo.queue()

    demo.launch(
        inbrowser=True,
        show_error=True,
        css=CSS,
    )