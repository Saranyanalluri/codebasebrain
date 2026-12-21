import type {
  Citation,
  GraphResponse,
  ImpactChanges,
  ImpactResult,
  IndexMode,
  JobRecord,
  Page,
  ProblemDetail,
  QueryHistoryRecord,
  QueryResponse,
  RepositoryRecord,
  SavedAnswerRecord,
  SourceSpec,
  SymbolItem,
} from "./types";

const API_BASE = "/api/v1";
let accessToken: string | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export interface SignedInUser {
  username: string;
  display_name: string | null;
}

interface Session {
  access_token: string;
  user: SignedInUser;
}

export class ApiError extends Error {
  status: number;
  problem: ProblemDetail;

  constructor(status: number, problem: ProblemDetail) {
    super(problem.message);
    this.status = status;
    this.problem = problem;
  }
}

async function requestResponse(url: string, init?: RequestInit): Promise<Response> {
  const token = accessToken;
  const headers = new Headers(init?.headers);
  if (token && url.startsWith(API_BASE + "/")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init?.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(url, { ...init, headers });
  if (!resp.ok) {
    if (resp.status === 401 && token && token === accessToken) {
      setAccessToken(null);
      window.dispatchEvent(new Event("codebasebrain:session-expired"));
    }
    let problem: ProblemDetail = {
      code: "http_error",
      message: `Request failed with status ${resp.status}`,
      details: [],
    };
    try {
      const data = await resp.json();
      if (data?.error) {
        problem = data.error;
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new ApiError(resp.status, problem);
  }
  return resp;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await requestResponse(url, init);
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<{ status: string }>("/health"),
  ready: () => request<{ status: string }>("/ready"),
  me: () => request<SignedInUser>(`${API_BASE}/auth/me`),
  authenticate: (mode: "login" | "register", username: string, password: string) =>
    request<Session>(`${API_BASE}/auth/${mode}`, {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  listRepositories: (offset = 0, limit = 50) =>
    request<Page<RepositoryRecord>>(`${API_BASE}/repositories?offset=${offset}&limit=${limit}`),
  getRepository: (repoId: string) => request<RepositoryRecord>(`${API_BASE}/repositories/${repoId}`),
  registerRepository: (name: string, source: SourceSpec) =>
    request<RepositoryRecord>(`${API_BASE}/repositories`, {
      method: "POST",
      body: JSON.stringify({ name, source }),
    }),
  deleteRepository: (repoId: string) =>
    request<void>(`${API_BASE}/repositories/${repoId}`, { method: "DELETE" }),
  startJob: (repoId: string, mode: IndexMode = "incremental") =>
    request<JobRecord>(`${API_BASE}/repositories/${repoId}/jobs`, {
      method: "POST", body: JSON.stringify({ mode }),
    }),
  listJobs: (repoId: string, offset = 0, limit = 20) =>
    request<Page<JobRecord>>(`${API_BASE}/repositories/${repoId}/jobs?offset=${offset}&limit=${limit}`),
  getJob: (jobId: string) => request<JobRecord>(`${API_BASE}/jobs/${jobId}`),
  cancelJob: (jobId: string) =>
    request<JobRecord>(`${API_BASE}/jobs/${jobId}/cancel`, { method: "POST" }),
  query: async (repoId: string, question: string, top_k = 5): Promise<QueryResponse> => {
    const resp = await requestResponse(`${API_BASE}/repositories/${repoId}/query`, {
      method: "POST",
      body: JSON.stringify({ question, top_k }),
    });
    const body = (await resp.json()) as QueryResponse;
    body.query_id = resp.headers.get("X-Query-Id");
    return body;
  },
  listQueries: (repoId: string, offset = 0, limit = 20) =>
    request<Page<QueryHistoryRecord>>(`${API_BASE}/repositories/${repoId}/queries?offset=${offset}&limit=${limit}`),
  deleteQuery: (queryId: string) =>
    request<void>(`${API_BASE}/queries/${queryId}`, { method: "DELETE" }),
  saveAnswer: (
    repoId: string,
    payload: {
      title?: string | null;
      question: string;
      answer: string;
      answer_truncated: boolean;
      index_job_id?: string | null;
      query_history_id?: string | null;
      primary_citation_document_id?: number | null;
      citations: Citation[];
    },
  ) =>
    request<SavedAnswerRecord>(`${API_BASE}/repositories/${repoId}/saved-answers`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listSavedAnswers: (repoId: string, offset = 0, limit = 20) =>
    request<Page<SavedAnswerRecord>>(
      `${API_BASE}/repositories/${repoId}/saved-answers?offset=${offset}&limit=${limit}`,
    ),
  deleteSavedAnswer: (answerId: string) =>
    request<void>(`${API_BASE}/saved-answers/${answerId}`, { method: "DELETE" }),
  searchSymbols: (repoId: string, q = "", offset = 0, limit = 25) =>
    request<Page<SymbolItem>>(
      `${API_BASE}/repositories/${repoId}/symbols?q=${encodeURIComponent(q)}&offset=${offset}&limit=${limit}`,
    ),
  getSymbolSource: (repoId: string, documentId: number, indexJobId?: string) => {
    const params = indexJobId ? `?index_job_id=${encodeURIComponent(indexJobId)}` : "";
    return request<Citation>(`${API_BASE}/repositories/${repoId}/symbols/${documentId}/source${params}`);
  },
  getGraph: (repoId: string, symbolId?: string, offset = 0, limit = 50) => {
    const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    if (symbolId) params.set("symbol_id", symbolId);
    return request<GraphResponse>(`${API_BASE}/repositories/${repoId}/graph?${params.toString()}`);
  },
  impactChanges: (repoId: string, jobId: string, offset: number) => {
    const params = new URLSearchParams({ index_job_id: jobId, offset: String(offset), limit: "20" });
    return request<ImpactChanges>(`${API_BASE}/repositories/${repoId}/impact/changes?${params}`);
  },
  analyzeImpact: (repoId: string, jobId: string, target: { symbol_id: string } | { change_id: number },
                  depth: number, limit: number, relation: "all" | "callers") => {
    const params = new URLSearchParams({ index_job_id: jobId, depth: String(depth), limit: String(limit), relation });
    for (const [key, value] of Object.entries(target)) params.set(key, String(value));
    return request<ImpactResult>(`${API_BASE}/repositories/${repoId}/impact?${params}`);
  },
};
