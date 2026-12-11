# RAG Workbench

Build, test and compare retrieval-augmented generation (RAG) pipelines in a hosted workspace, then export the one you pick and run it on your own machine.

Choosing a RAG setup usually means guessing: which chunking, which embedder, which vector store? RAG Workbench lets you try the options on your own documents, see the results side by side, and take the winning configuration with you.

## How it works

1. **Configure.** Pick your pipeline options in a config panel.
2. **Build.** Upload documents. The workspace parses, chunks, embeds and indexes them.
3. **Query.** Ask questions and inspect what gets retrieved.
4. **Benchmark.** Compare configurations on retrieval quality and runtime.
5. **Bundle.** Export your chosen configuration as a deployable package.

## 1. Config panel

Every stage of the pipeline is a swappable component, chosen in the panel and stored in one config file.

| Stage | What you choose |
|---|---|
| Parsing and chunking | Chunker type, max tokens, heading hierarchy on or off, section enrichment on or off |
| Embedding | Dense model, sparse method (for example BM25), or both |
| Vector store | Store type and index settings |
| Retrieval | Dense, sparse or hybrid; fusion method; top-k |
| Reranking | None, or a reranker of your choice |
| Answering | Extractive (returns the best passage with citation) or a generator of your choice |

Each option sits behind a small interface (parser, embedder, store, reranker), so adding a new option means adding one adapter, not changing the pipeline.

## 2. Parsing and chunking

Documents (PDF, DOCX, Markdown) are parsed and chunked with [Docling](https://github.com/docling-project/docling), so structure is preserved instead of cutting text at arbitrary lengths.

- **Heading hierarchy.** Docling can infer nested heading levels. Each chunk carries its heading path.
- **Section enrichment.** For numbered sections like `3.1.2`, a post-chunk step derives the parents (`3.1`, `3`) from the numbering. Each chunk then stores `section_number`, `section_path`, `parent_section` and `top_section`.
- **Context for embedding.** The text embedded for each chunk is the heading path plus the chunk text, so a sentence like "supports up to 1,000 employees" keeps its topic. The plain text is stored for display and citation.
- **Chunk preview.** Before indexing, you see every chunk with its metadata: heading path, source file, pages, content type and token count. You can filter chunks and export them as JSONL.

Failures are explicit. If a document can't be parsed, you get a clear error and not a silent switch to another method.

## 3. Build the pipeline

When you click **Index**, the workspace:
1. Computes embeddings from the contextualized text.
2. Writes vectors and metadata (headings, source, pages, section fields) to the chosen vector store.
3. Uses deterministic IDs, so re-indexing the same document never creates duplicates.

The hosted workspace keeps the index in memory for fast experiments. It's cleared when you reset or the session ends.

## 4. Query

Ask a question and the workspace runs the configured retrieval:
- Dense and sparse search run in parallel and are combined with Reciprocal Rank Fusion (RRF).
- An optional reranker reorders the top candidates.
- The answer comes back with a citation: file, heading path and chunk ID.
- If nothing relevant is found, the workspace says so instead of guessing.

Every result shows the retrieved chunks, their metadata and their scores at each stage (dense, sparse, fused, reranked).

## 5. Benchmarks

**Qualitative and retrieval quality (in the workspace).** Add your own test questions, each marked with the passage that should answer it, plus questions that can't be answered. The workspace reports:
- hit rate@k and MRR for each configuration (dense only, sparse only, hybrid, hybrid with rerank),
- whether it correctly abstains on unanswerable questions,
- a side-by-side view of retrieved chunks for the same query across configurations.

**Runtime benchmarks (on your machine).** Latency and memory depend on hardware, so the hosted workspace doesn't present its own timings as yours. A benchmark script runs inside the exported bundle and reports:
- p50 and p95 latency per stage (embed, search, fusion, rerank),
- ingestion speed,
- peak RAM and cold-start time.

Published reference numbers, if shown, are labeled with the exact machine they came from.

## 6. Bundle and export

Once you've chosen a configuration, the bundler generates a package you can run anywhere:
