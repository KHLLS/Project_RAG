# 0006 Orkestrasi LangChain (`langchain-core` LCEL) di atas retrieval hibrida dan OpenCode Go

**Status:** accepted
**Tanggal:** 2026-11-26
**Terkait:** ADR 0002 (retrieval hibrida), ADR 0003 (koki OpenCode Go), ADR 0004 (guardrail JeV), ADR 0005 (embedding Kenari Qwen3)

## Context

Judul riset proyek ini adalah *Implementing RAG with LangChain and pgvector for Indonesian Home Cooking Recipes*, tetapi sampai ADR 0005 lapisan RAG (`rag/retrieve.py`, `prompts/chef.py`, `rag/client.py`, `rag/answer.py`) masih ditulis sebagai fungsi Python biasa tanpa primitif LangChain. Di sisi lain, jalur retrieval SQL hibrida (`pgvector` cosine + `pg_trgm` title similarity) sudah terukur mencapai `production.hit_rate = 0.76` (jauh di atas baseline vektor murni `0.167`), dan gateway OpenCode Go mewajibkan header `User-Agent`, `x-opencode-session`, parameter `reasoning_effort="none"`, serta deteksi `finish_reason="length"`.

## Decision

Lapisan orkestrasi RAG memakai **`langchain-core`** (LCEL) di `rag/chain.py` melalui dua adapter tipis atas modul yang sudah ada:

1. `RecipeRetriever(BaseRetriever)` membungkus `rag/retrieve.py` untuk menghasilkan `langchain_core.documents.Document` beserta metadata provenance (`recipe_id`, `title`, `category`, `source_url`, `loves`).
2. `OpenCodeChatModel(BaseChatModel)` membungkus `rag/client.py` agar tetap memakai transport stdlib, header wajib OpenCode Go, `reasoning_effort="none"`, dan penjaga `finish_reason="length"`.
3. `ChatPromptTemplate | OpenCodeChatModel | StrOutputParser` menyusun rantai generasi di `rag/answer.py`, sementara guardrail System One (`jev-1.14`) tetap berdiri di luar chain sebagai gerbang pra- dan pasca-generasi.

Alternatif yang ditolak: mengganti penuh ke `langchain-postgres` (`PGVector`) dan `langchain-openai` (`ChatOpenAI`), karena `PGVector` standar tidak memakai skor hibrida `pg_trgm` (berisiko menjatuhkan recall ke baseline vektor murni `0.167`) serta memaksa skema tabel baru, sedangkan `ChatOpenAI` menambah dependensi dan tidak menjaga kontrak error/header khusus OpenCode Go.

## Consequences

- Proyek benar-benar memakai orkestrasi LangChain (`BaseRetriever`, `Document`, `ChatPromptTemplate`, `BaseChatModel`, LCEL) yang mudah diuji secara offline lewat dependency injection.
- Retrieval hibrida `0.76`, skema `chunks`, kontrak `answer()`, dan guardrail `jev-1.14` tetap utuh tanpa regresi.
- Dependensi tambahan dibatasi hanya `langchain-core`, bukan paket `langchain` penuh atau `langchain-postgres`/`langchain-openai`.

## Catatan implementasi (30 Nov 2026)

Jalur produksi tidak mengeksekusi rantai LCEL di `rag/chain.py`. `rag.answer.answer` menetapkan `use_agent = agent_fn is not None or (retrieve_fn is None and chat_fn is None)`, dan `ui.state.resolve` hanya mengisi `pinned`, `image`, `in_conversation`, `history`; jadi `use_agent` selalu `True` dan generasi berjalan lewat `rag.agent.run_agent`. `chain.py` tetap dipakai sebagai seam untuk pemanggil yang menyuntik `retrieve_fn`/`chat_fn` (tes dan eval), dan keputusan di atas tidak diubah. Menjadikan LCEL jalur produksi adalah perubahan perilaku yang menuntut eval ulang agent versus chain, bukan perapian kode.
