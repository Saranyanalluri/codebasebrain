import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile

import numpy as np

from app.retrieval import RetrievalResult


DOCUMENTS_PATH = Path("data/indexes/code_documents.json")
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
CACHE_FORMAT = 1


class SemanticRetriever:
    def __init__(self, documents_path=DOCUMENTS_PATH):
        from sentence_transformers import SentenceTransformer

        documents_path = Path(documents_path)
        source = documents_path.read_bytes()
        self.documents = json.loads(source)
        if not self.documents:
            raise ValueError("The code document index is empty.")

        self.model = SentenceTransformer(
            MODEL_NAME,
            revision=MODEL_REVISION,
            device="cpu",
        )
        cache_path = documents_path.with_suffix(".embeddings.npz")
        fingerprint = f"{CACHE_FORMAT}:{MODEL_REVISION}:{hashlib.sha256(source).hexdigest()}"
        shape = (len(self.documents), self.model.get_embedding_dimension())
        self.embeddings = self._load_cache(cache_path, fingerprint, shape)
        if self.embeddings is None:
            texts = [self._build_search_text(document) for document in self.documents]
            self.embeddings = self.model.encode(texts, normalize_embeddings=True)
            self._save_cache(cache_path, fingerprint)

    @staticmethod
    def _load_cache(path, fingerprint, shape):
        try:
            with np.load(path, allow_pickle=False) as cache:
                if cache["fingerprint"].item() != fingerprint:
                    return None
                embeddings = cache["embeddings"]
        except (OSError, ValueError, KeyError, EOFError, BadZipFile):
            return None

        if (
            embeddings.shape == shape
            and embeddings.dtype == np.float32
            and np.isfinite(embeddings).all()
        ):
            return embeddings
        return None

    def _save_cache(self, path, fingerprint):
        temporary_path = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                np.savez(temporary, fingerprint=fingerprint, embeddings=self.embeddings)
            temporary_path.replace(path)
        except OSError:
            # The cache is optional on a read-only index or if another reader has it open.
            pass
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _build_search_text(self, document):
        return (
            f"{document['qualified_name']} "
            f"{document['name']} "
            f"{document['type']} "
            f"{document['file']} "
            f"{document['text']}"
        )

    def search(self, query, top_k=5):
        query_embedding = self.model.encode(
            [query],
            normalize_embeddings=True,
        )[0]

        scores = np.dot(self.embeddings, query_embedding)

        top_indices = np.argsort(scores)[::-1][:top_k]

        results = []

        for index in top_indices:
            document = self.documents[index]

            results.append(
                RetrievalResult(
                    document_id=document["id"],
                    qualified_name=document["qualified_name"],
                    file=document["file"],
                    line=document["line"],
                    score=float(scores[index]),
                    source="semantic",
                    retriever="MiniLM",
                )
            )

        return results


if __name__ == "__main__":
    retriever = SemanticRetriever()

    queries = [
        "how does Flask process a request",
        "send a static file",
        "manage user sessions",
    ]

    for query in queries:
        print(f"\nQuery: {query}")

        results = retriever.search(query, top_k=5)

        for rank, result in enumerate(results, 1):
            print(
                f"{rank}. "
                f"{result.qualified_name} "
                f"({result.score:.4f}) "
                f"{result.file}:{result.line}"
            )
