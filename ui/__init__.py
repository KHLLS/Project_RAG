"""Streamlit surface for the RAG chef (frontend lane).

`ui.state` holds the conversation model and is Streamlit-free so it can be
tested without a browser; `ui.components` renders that model to HTML;
`ui.styles` owns the design tokens; `ui.app` wires the three to Streamlit and
calls `rag.answer.answer` only through `ui.service.ask`.
"""
