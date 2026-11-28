---
title: Agentic RAG
emoji: 📚
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Multi-agent RAG with hybrid search, web search and data analysis
---

# Agentic RAG: live demo

A multi-agent retrieval-augmented generation system: hybrid search over documents, live web search,
sandboxed pandas analysis with charts, and a verifier that fact-checks every answer.

The demo is preloaded with documents and data from **Larkspur Robotics, a fictional company**, so
answers can only come from retrieval. You can also upload your own documents (up to 8 MB). Uploads
are shared with other visitors and reset whenever the Space restarts.

Answers use a free hosted model; when its daily limit is reached, a small local model takes over
(slower, about a minute per answer). The Space sleeps after 48 hours without visitors, so the first
visit after that takes a minute or two to start.

Source code, architecture and evaluation results: see the GitHub repository linked from this Space.
