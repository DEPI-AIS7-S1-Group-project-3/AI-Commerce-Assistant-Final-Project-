# RAG ingestion

How a file a seller uploads becomes chunks that retrieval can search. This covers receiving,
parsing, cleaning, chunking and metadata. Embeddings and Qdrant are described in
[rag-indexing.md](rag-indexing.md), search in [rag-retrieval.md](rag-retrieval.md). The Support
Agent reads a store's documents when a customer asks about an order from that store.

## Flow

```text
upload -> check type and size -> parse -> clean -> chunk -> label -> PostgreSQL
```

| Step | File |
|---|---|
| API | `api/routes/knowledge.py` |
| Rules (limits, duplicates, ownership) | `services/knowledge.py` |
| PDF, DOCX, TXT parsing | `rag/parsers.py` |
| Arabic reading order in PDFs | `rag/bidi.py` |
| Cleaning | `rag/cleaning.py` |
| Headings and chunking | `rag/headings.py`, `rag/chunking.py` |
| Language, policy type, chunk metadata | `rag/metadata.py` |
| Tables | `knowledge_documents`, `knowledge_chunks` |

## API (seller token required)

| Method | Path | Body | Success |
|---|---|---|---|
| POST | `/seller/documents` | multipart: `file`, optional `policy_type` | 201 document with its chunks |
| GET | `/seller/documents` | | 200 documents of the store, newest first |
| GET | `/seller/documents/{id}` | | 200 document with its chunks |
| DELETE | `/seller/documents/{id}` | | 204 |

```bash
curl -X POST http://localhost:8000/seller/documents \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@returns.pdf" -F "policy_type=returns"
```

`policy_type`: `shipping`, `returns`, `warranty`, `cancellation`, `payment`, `privacy`,
`general`. Leave it out to label each section automatically from its headings.

To change a document, delete it and upload the new file.

| Status | `code` | When |
|---|---|---|
| 404 | `document_not_found` | unknown id, or another store's document |
| 409 | `duplicate_document` | this store already has the same file (`details.document_id`) |
| 409 | `document_limit` | the store reached `RAG_MAX_DOCUMENTS_PER_STORE` |
| 413 | `file_too_large` | larger than `RAG_MAX_FILE_MB` |
| 415 | `unsupported_file_type` | not PDF, DOCX or TXT (checked from the content too) |
| 422 | `empty_document` | no text, for example a scanned PDF |
| 422 | `encrypted_document` | password protected PDF |
| 422 | `document_too_long` | more than 100 PDF pages or 500,000 characters |
| 422 | `invalid_document` | damaged file or unknown text encoding |

## Parsing and cleaning

- **TXT:** UTF-8, UTF-16 with a byte-order mark, or Windows Arabic (cp1256).
- **DOCX:** paragraphs and tables in reading order; Word heading styles become headings.
- **PDF:** each line is rebuilt from the position of its glyphs, because common extractors
  reverse Arabic words or move numbers. Headings come from numbering or a larger font.
- **Cleaning:** Arabic presentation forms become normal letters; invisible direction marks,
  tatweel and control codes are removed; repeated headers, footers and page numbers are
  dropped. Arabic letters are **not** folded, so quoted text matches the store's file.

## Chunking

A chunk never crosses a heading, so it has one section to cite. Long sections are split on
paragraphs, then sentences, then words, up to `RAG_CHUNK_SIZE` characters (900), repeating
about `RAG_CHUNK_OVERLAP` characters (150) of whole sentences. Changing these settings affects
new uploads only.

## Chunk metadata

`rag/metadata.chunk_payload(document, chunk, store_name)` returns what will be stored next to
each vector:

`store_id`, `store_name`, `document_id`, `source`, `file_type`, `policy_type`, `language`,
`section_title`, `section_no`, `page_start`, `page_end`, `chunk_id`, `chunk_index`.

**Every search must filter on `store_id`.** A store is a row in `sellers`, and `store_id` is its
id everywhere in the code. It comes from the token or from the customer's own order, never from
the request or the model (see "Store isolation" in `architecture.md`).

## Known limits

- No OCR: scanned PDFs are rejected.
- PDF layouts with several columns can interleave the columns. Tables are read line by line.
- Some PDF producers map a letter and its diacritic wrongly (seen with LibreOffice: an extra
  shadda), or lose a letter inside a font ligature. This is in the file itself. Check the
  returned chunks after uploading; DOCX and TXT do not have this problem.
- Word automatic list numbers are not part of the text.
- The file itself is not kept, only its chunks.
