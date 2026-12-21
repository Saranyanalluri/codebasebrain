import { FormEvent, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  Bookmark,
  BookOpen,
  CheckCircle2,
  Code2,
  Database,
  FolderGit2,
  GitBranch,
  History,
  Loader2,
  Play,
  Plus,
  Search,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import { ApiError, api, type SignedInUser } from "./api";
import { AuthGate } from "./AuthGate";
import { ImpactView } from "./ImpactView";
import type {
  Citation,
  GraphResponse,
  IndexMode,
  JobRecord,
  QueryHistoryRecord,
  QueryResponse,
  RepositoryRecord,
  SavedAnswerRecord,
  SymbolItem,
} from "./types";

type Tab = "ask" | "explore" | "impact" | "jobs" | "saved";

const ACTIVE_STATUSES = new Set(["queued", "running", "cancelling"]);
const evidenceReasons = {
  ambiguous_or_unknown_symbol: "The target is missing or ambiguous. Specify its module and symbol name.",
  unsupported_question: "This question falls outside the supported source and direct dependency checks.",
  insufficient_source_evidence: "The index did not contain enough source evidence for this part.",
  dependency_unverified: "The static graph does not verify this relationship. Runtime behavior may differ.",
  clause_limit: "Only the first five parts were checked.",
};

export default function App() {
  return <AuthGate>{(user, signOut) => <Dashboard user={user} signOut={signOut} />}</AuthGate>;
}

function SourceExcerpt({ citation }: { citation: Citation }) {
  return (
    <pre tabIndex={0} aria-label={`Source excerpt from ${citation.file}`} className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-300">
      <code>{citation.excerpt.trimEnd().split("\n").map((line, offset) => (
        <span className="block" key={offset}><span aria-hidden="true" className="mr-3 inline-block min-w-7 select-none text-right text-slate-500">{citation.line + offset}</span>{line}{"\n"}</span>
      ))}</code>
    </pre>
  );
}

function Dashboard({ user, signOut }: { user: SignedInUser | null; signOut: () => void }) {
  const [ready, setReady] = useState<boolean | null>(null);
  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("ask");
  const [error, setError] = useState<string | null>(null);
  const [loadingRepos, setLoadingRepos] = useState(true);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [pendingRepo, setPendingRepo] = useState<string | null>(null);

  // Register form
  const [showRegister, setShowRegister] = useState(false);
  const [regName, setRegName] = useState("");
  const [regKind, setRegKind] = useState<"local" | "github">("local");
  const [regPath, setRegPath] = useState("");
  const [regUrl, setRegUrl] = useState("");
  const [regSubdir, setRegSubdir] = useState("");
  const [registering, setRegistering] = useState(false);

  // Jobs
  const [jobs, setJobs] = useState<JobRecord[]>([]);

  // Ask
  const [question, setQuestion] = useState("");
  const [topK, setTopK] = useState(5);
  const [querying, setQuerying] = useState(false);
  const [queryResult, setQueryResult] = useState<QueryResponse | null>(null);
  const [saveTitle, setSaveTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  // Explore
  const [symbolQuery, setSymbolQuery] = useState("");
  const [symbols, setSymbols] = useState<SymbolItem[]>([]);
  const [symbolPage, setSymbolPage] = useState<{ query: string; offset: number; total: number } | null>(null);
  const [searching, setSearching] = useState(false);
  const [inspecting, setInspecting] = useState(false);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [graphSymbolId, setGraphSymbolId] = useState<string | null>(null);

  // History & Saved
  const [history, setHistory] = useState<QueryHistoryRecord[]>([]);
  const [savedAnswers, setSavedAnswers] = useState<SavedAnswerRecord[]>([]);

  const selectedRepo = repos.find((r) => r.id === selectedId) ?? null;
  const activeIndexId = selectedRepo?.active_index_job_id ?? null;
  const indexView = useRef({ repository: selectedId, index: activeIndexId });
  const detailRequest = useRef(0);
  const inspectionRequest = useRef(0);
  const activeJobId = jobs.find((job) => ACTIVE_STATUSES.has(job.status))?.id;
  const jobBusy = Boolean(activeJobId || loadingDetails || pendingRepo === selectedId);
  const graphNodes = new Map(graph?.nodes.map((node) => [node.symbol_id, node]));
  const graphName = (id: string) => graphNodes.get(id)?.module_qualified_name || graphNodes.get(id)?.qualified_name || id;

  const handleError = (err: unknown) => {
    if (err instanceof ApiError) {
      const field = err.problem.details?.[0];
      setError(field ? `${err.message} ${field.location.join(" · ")} — ${field.message}` : err.message);
    } else if (err instanceof Error) {
      setError(err.message);
    } else {
      setError("Unexpected error occurred.");
    }
  };

  const loadRepositories = useCallback(async () => {
    try {
      const page = await api.listRepositories(0, 50);
      setRepos(page.items);
      setSelectedId((prev) => {
        if (prev && page.items.some((r) => r.id === prev)) return prev;
        return page.items[0]?.id ?? null;
      });
    } catch (err) {
      handleError(err);
    } finally {
      setLoadingRepos(false);
    }
  }, []);

  const loadRepoDetails = useCallback(async (repoId: string) => {
    if (indexView.current.repository !== repoId) return;
    const request = ++detailRequest.current;
    const current = () => indexView.current.repository === repoId && request === detailRequest.current;
    try {
      const [repo, jobPage, historyPage, savedPage] = await Promise.all([
        api.getRepository(repoId),
        api.listJobs(repoId, 0, 20),
        api.listQueries(repoId, 0, 20),
        api.listSavedAnswers(repoId, 0, 20),
      ]);
      if (!current()) return;
      setRepos((previous) => previous.map((item) => item.id === repoId ? repo : item));
      setJobs(jobPage.items);
      setHistory(historyPage.items);
      setSavedAnswers(savedPage.items);
    } catch (err) {
      if (current()) handleError(err);
    } finally {
      if (current()) setLoadingDetails(false);
    }
  }, []);

  const connect = useCallback(async () => {
    setReady(null);
    setError(null);
    try {
      await api.ready();
      setReady(true);
      await loadRepositories();
    } catch {
      setReady(false);
      setLoadingRepos(false);
    }
  }, [loadRepositories]);
  useEffect(() => { void connect(); }, [connect]);

  useLayoutEffect(() => {
    indexView.current = { repository: selectedId, index: activeIndexId };
    setQueryResult(null);
    setSelectedCitation(null);
    setGraph(null);
    setGraphSymbolId(null);
    setSymbols([]);
    setSymbolPage(null);
    setSearching(false);
    setInspecting(false);
    setQuerying(false);
    setSaving(false);
    setSaveTitle("");
    setSavedNotice(null);
  }, [selectedId, activeIndexId]);

  useLayoutEffect(() => {
    ++detailRequest.current;
    setJobs([]);
    setHistory([]);
    setSavedAnswers([]);
    setLoadingDetails(Boolean(selectedId));
    if (selectedId) void loadRepoDetails(selectedId);
  }, [selectedId, loadRepoDetails]);

  // Poll active jobs
  useEffect(() => {
    if (!selectedId || !activeJobId) return;
    let stopped = false;
    let timer: number;
    async function poll(repoId: string, jobId: string) {
      try {
        const updated = await api.getJob(jobId);
        if (stopped) return;
        setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
        if (!ACTIVE_STATUSES.has(updated.status)) {
          await loadRepositories();
          await loadRepoDetails(repoId);
          return;
        }
      } catch (err) {
        if (!stopped) handleError(err);
      }
      if (!stopped) timer = window.setTimeout(() => void poll(repoId, jobId), 750);
    }
    timer = window.setTimeout(() => void poll(selectedId, activeJobId), 500);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [activeJobId, selectedId, loadRepositories, loadRepoDetails]);

  const handleRegister = async (e: FormEvent) => {
    e.preventDefault();
    if (registering || !regName.trim() || !(regKind === "local" ? regPath : regUrl).trim()) return;
    setError(null);
    setRegistering(true);
    try {
      const source =
        regKind === "local"
          ? { kind: "local" as const, path: regPath.trim() }
          : {
              kind: "github" as const,
              url: regUrl.trim(),
              subdirectory: regSubdir.trim() || null,
            };
      const created = await api.registerRepository(regName.trim(), source);
      setRegName("");
      setRegPath("");
      setRegUrl("");
      setRegSubdir("");
      setShowRegister(false);
      await loadRepositories();
      setSelectedId(created.id);
      setTab("ask");
    } catch (err) {
      handleError(err);
    } finally {
      setRegistering(false);
    }
  };

  const handleStartJob = async (repoId: string, mode: IndexMode = "incremental") => {
    if (pendingRepo) return;
    setPendingRepo(repoId);
    setError(null);
    try {
      const job = await api.startJob(repoId, mode);
      if (repoId === indexView.current.repository) {
        setJobs((prev) => [job, ...prev]);
      } else {
        setSelectedId(repoId);
      }
      setTab("jobs");
    } catch (err) {
      handleError(err);
    } finally {
      setPendingRepo(null);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    setError(null);
    try {
      const updated = await api.cancelJob(jobId);
      setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
    } catch (err) {
      handleError(err);
    }
  };

  const handleDeleteRepo = async (repo: RepositoryRecord) => {
    if (pendingRepo || !window.confirm(`Delete ${repo.name} and its index, query history, and saved answers?`)) return;
    setPendingRepo(repo.id);
    setError(null);
    try {
      await api.deleteRepository(repo.id);
      await loadRepositories();
    } catch (err) {
      handleError(err);
    } finally {
      setPendingRepo(null);
    }
  };

  const handleQuery = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedId || !activeIndexId || querying || !question.trim()) return;
    const view = indexView.current;
    setError(null);
    setSavedNotice(null);
    setQueryResult(null);
    setSaveTitle("");
    setQuerying(true);
    try {
      const result = await api.query(selectedId, question.trim(), topK);
      if (view !== indexView.current || result.repository_id !== view.repository || result.index_job_id !== view.index) return;
      setQueryResult(result);
      void loadRepoDetails(selectedId);
    } catch (err) {
      if (view === indexView.current) handleError(err);
    } finally {
      if (view === indexView.current) setQuerying(false);
    }
  };

  const handleSaveAnswer = async () => {
    if (!selectedId || !queryResult || saving || savedNotice) return;
    const view = indexView.current;
    setError(null);
    setSaving(true);
    try {
      await api.saveAnswer(selectedId, {
        title: saveTitle.trim() || null,
        question: queryResult.question,
        answer: queryResult.answer,
        answer_truncated: queryResult.answer_truncated,
        index_job_id: queryResult.index_job_id,
        query_history_id: queryResult.query_id ?? null,
        primary_citation_document_id: queryResult.primary_citation_document_id,
        citations: queryResult.citations,
      });
      if (view === indexView.current) {
        setSaveTitle("");
        setSavedNotice("Saved answer & citations to catalog.");
      }
      void loadRepoDetails(selectedId);
    } catch (err) {
      if (view === indexView.current) handleError(err);
    } finally {
      if (view === indexView.current) setSaving(false);
    }
  };

  const searchSymbols = async (query: string, offset = 0) => {
    if (!selectedId || !activeIndexId || searching) return;
    setError(null);
    const view = indexView.current;
    setSearching(true);
    try {
      const page = await api.searchSymbols(selectedId, query.trim(), offset, 30);
      if (view !== indexView.current) return;
      setSymbols(page.items);
      setSymbolPage({ query, offset, total: page.total });
    } catch (err) {
      if (view === indexView.current) handleError(err);
    } finally {
      if (view === indexView.current) setSearching(false);
    }
  };

  const inspectSymbol = async (
    docId: number, symbolId: string | null, indexJobId = selectedRepo?.active_index_job_id,
  ) => {
    if (!selectedId) return;
    setError(null);
    setTab("explore");
    const view = indexView.current;
    const request = ++inspectionRequest.current;
    const current = () => view === indexView.current && request === inspectionRequest.current;
    setSelectedCitation(null);
    setGraph(null);
    setInspecting(true);
    try {
      const [cit, graphRes] = await Promise.all([
        api.getSymbolSource(selectedId, docId, indexJobId ?? undefined),
        api.getGraph(selectedId, symbolId ?? undefined, 0, 40),
      ]);
      if (!current()) return;
      if (indexJobId && graphRes.index_job_id !== indexJobId) {
        throw new Error("The index changed. Run the query or symbol search again.");
      }
      setSelectedCitation(cit);
      setGraph(graphRes);
      setGraphSymbolId(symbolId);
    } catch (err) {
      if (current()) handleError(err);
    } finally {
      if (current()) setInspecting(false);
    }
  };

  const pageGraph = async (offset: number) => {
    if (!selectedId || !activeIndexId || inspecting) return;
    const view = indexView.current;
    const request = ++inspectionRequest.current;
    const current = () => view === indexView.current && request === inspectionRequest.current;
    setError(null);
    setInspecting(true);
    try {
      const page = await api.getGraph(selectedId, graphSymbolId ?? undefined, offset, 40);
      if (!current()) return;
      if (page.index_job_id !== activeIndexId) throw new Error("The index changed. Select the symbol again.");
      setGraph(page);
    } catch (err) {
      if (current()) handleError(err);
    } finally {
      if (current()) setInspecting(false);
    }
  };

  const removeRecord = async (kind: "query" | "answer", id: string) => {
    if (!selectedId || !window.confirm(`Delete this ${kind === "query" ? "query history entry" : "saved answer"}?`)) return;
    setError(null);
    try {
      await (kind === "query" ? api.deleteQuery(id) : api.deleteSavedAnswer(id));
      await loadRepoDetails(selectedId);
    } catch (err) {
      handleError(err);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <a href="#workspace" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-slate-900 focus:p-3">Skip to workspace</a>
      <header className="border-b border-slate-800 bg-slate-900/70 px-4 py-3 sm:px-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="h-9 w-9 rounded-lg bg-indigo-600/20 border border-indigo-500/40 flex items-center justify-center text-indigo-400">
            <Code2 className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold tracking-tight">CodebaseBrain</h1>
            <p className="text-xs text-slate-400">Module-Aware Code Graph &amp; Citation Explorer</p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs">
          {user && (
            <button onClick={signOut} className="rounded-md border border-slate-700 px-2.5 py-1 hover:bg-slate-800">
              Sign out
            </button>
          )}
          <span role="status"
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
              ready === true
                ? "bg-emerald-950/60 border-emerald-700/60 text-emerald-300"
                : ready === false
                  ? "bg-rose-950/60 border-rose-700/60 text-rose-300"
                  : "bg-slate-800 border-slate-700 text-slate-300"
            }`}
          >
            <Database className="h-3.5 w-3.5" />
            {ready === true ? "API & Catalog Ready" : ready === false ? "API Unavailable" : "Connecting..."}
          </span>
          {ready === false && <button className="text-indigo-300 underline" onClick={() => void connect()}>Retry connection</button>}
        </div>
      </header>

      {error && (
        <div className="bg-rose-950/70 border-b border-rose-800 px-4 py-2.5 text-sm text-rose-200 flex items-center justify-between gap-3">
          <span role="alert" className="min-w-0 break-words">{error}</span>
          <button onClick={() => setError(null)} className="text-rose-300 hover:text-white text-xs underline">
            Dismiss
          </button>
        </div>
      )}

      <div className="flex-1 flex flex-col lg:flex-row">
        {/* Sidebar: Repositories */}
        <aside aria-label="Repository catalog" className="w-full lg:w-80 lg:shrink-0 border-b lg:border-b-0 lg:border-r border-slate-800 bg-slate-900/40 p-4 flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Repositories</h2>
            <button
              onClick={() => setShowRegister((v) => !v)}
              aria-expanded={showRegister}
              aria-controls={showRegister ? "register-repository" : undefined}
              className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-500 text-white transition"
            >
              <Plus className="h-3.5 w-3.5" /> Register
            </button>
          </div>

          {showRegister && (
            <form id="register-repository" onSubmit={handleRegister} className="bg-slate-900 border border-slate-800 rounded-lg p-3 space-y-2.5">
              <label className="block text-xs text-slate-300" htmlFor="repository-name">Repository name</label>
              <input
                id="repository-name"
                type="text"
                required
                maxLength={120}
                placeholder="Repository name (e.g. Flask)"
                value={regName}
                onChange={(e) => setRegName(e.target.value)}
                className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm focus:outline-none focus:border-indigo-500"
              />
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                <button
                  type="button"
                  aria-pressed={regKind === "local"}
                  onClick={() => setRegKind("local")}
                  className={`py-1.5 rounded border ${
                    regKind === "local"
                      ? "bg-indigo-600/20 border-indigo-500 text-indigo-300"
                      : "bg-slate-950 border-slate-800 text-slate-400"
                  }`}
                >
                  Local Path
                </button>
                <button
                  type="button"
                  aria-pressed={regKind === "github"}
                  onClick={() => setRegKind("github")}
                  className={`py-1.5 rounded border ${
                    regKind === "github"
                      ? "bg-indigo-600/20 border-indigo-500 text-indigo-300"
                      : "bg-slate-950 border-slate-800 text-slate-400"
                  }`}
                >
                  Public GitHub
                </button>
              </div>
              {regKind === "local" ? (
                <label className="block space-y-1 text-xs text-slate-300">Local source directory
                  <input
                    type="text"
                    required
                    maxLength={400}
                    placeholder="Relative path under local_root"
                    value={regPath}
                    onChange={(e) => setRegPath(e.target.value)}
                    className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                  />
                  <span className="block text-slate-400">Use a path relative to the API source mount.</span>
                </label>
              ) : (
                <>
                  <label className="block space-y-1 text-xs text-slate-300">GitHub URL
                    <input
                      type="url"
                      required
                      maxLength={180}
                      placeholder="https://github.com/owner/repo"
                      value={regUrl}
                      onChange={(e) => {
                        const url = e.target.value;
                        if (url.trim() !== regUrl.trim()) setRegSubdir("");
                        setRegUrl(url);
                      }}
                      className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="block space-y-1 text-xs text-slate-300">Subdirectory (optional)
                    <input
                      type="text"
                      maxLength={400}
                      placeholder="Subdirectory (optional, blank indexes the whole repo)"
                      value={regSubdir}
                      onChange={(e) => setRegSubdir(e.target.value)}
                      className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                    />
                    <span className="block text-slate-400">Leave blank to index the repository root.</span>
                  </label>
                </>
              )}
              <button
                type="submit"
                disabled={registering}
                className="w-full py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-medium text-white"
              >
                {registering ? "Registering..." : "Create Repository"}
              </button>
            </form>
          )}

          <div className="space-y-2 overflow-y-auto">
            {loadingRepos && repos.length === 0 ? <p role="status" className="py-4 text-sm text-slate-400">Loading repositories…</p> : repos.length === 0 ? (
              <p className="text-sm text-slate-400 py-4">
                {ready === false ? "Reconnect to load your repositories." : "No repositories yet. Register a local directory or a public GitHub repository."}
              </p>
            ) : (
              repos.map((repo) => {
                const isSelected = repo.id === selectedId;
                return (
                  <div
                    key={repo.id}
                    className={`rounded-lg border p-3 transition ${
                      isSelected
                        ? "bg-indigo-950/30 border-indigo-500/60"
                        : "bg-slate-900/60 border-slate-800 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button type="button" aria-current={isSelected ? "true" : undefined} onClick={() => setSelectedId(repo.id)} className="min-w-0 flex-1 text-left rounded" title={repo.name}>
                        <div className="flex items-center gap-1.5 font-medium text-sm truncate">
                          <FolderGit2 className="h-4 w-4 text-indigo-400 shrink-0" />
                          <span className="truncate">{repo.name}</span>
                        </div>
                        <p className="text-xs text-slate-400 truncate mt-0.5">
                          {repo.source.kind === "local" ? repo.source.path : repo.source.url}
                        </p>
                      </button>
                      <button
                        onClick={() => void handleDeleteRepo(repo)}
                        aria-label={`Delete ${repo.name}`}
                        disabled={Boolean(pendingRepo) || (isSelected && jobBusy)}
                        title="Delete repository"
                        className="text-slate-500 hover:text-rose-400 p-1"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <div className="mt-2.5 flex items-center justify-between text-xs text-slate-400">
                      <span>
                        {repo.active_index_job_id
                          ? `${repo.document_count} ${repo.document_count === 1 ? "document" : "documents"} · ${repo.edge_count} ${repo.edge_count === 1 ? "edge" : "edges"}`
                          : "Not indexed"}
                      </span>
                      <button
                        onClick={() => void handleStartJob(repo.id)}
                        disabled={Boolean(pendingRepo) || (isSelected && jobBusy)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                      >
                        <Play className="h-3 w-3" /> {repo.active_index_job_id ? "Update index" : "Index"}
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Main Workspace */}
        <main id="workspace" tabIndex={-1} className="flex-1 flex flex-col min-w-0">
          {!selectedRepo ? (
            <div className="flex-1 flex items-center justify-center p-8 text-center text-slate-400">
              <div>
                <Sparkles className="h-10 w-10 mx-auto mb-3 text-slate-600" />
                <h2 className="text-lg font-semibold text-slate-200">Repository workspace</h2>
                <p className="mt-2 text-sm">Select or register a Python repository to begin indexing and querying.</p>
              </div>
            </div>
          ) : (
            <>
              {/* Tabs */}
              <div className="border-b border-slate-800 px-4 py-3 sm:px-6">
                <h2 className="break-words text-lg font-semibold">{selectedRepo.name}</h2>
                <p className="text-xs text-slate-400">{activeIndexId ? "Active index available" : "Awaiting first index"}</p>
              </div>
              <nav aria-label="Repository workspace" className="border-b border-slate-800 px-2 sm:px-6 flex flex-wrap items-center gap-1 bg-slate-900/30">
                {(
                  [
                    ["ask", "Ask & Citations", Sparkles],
                    ["explore", "Symbols & Graph", GitBranch],
                    ["impact", "Impact Analysis", GitBranch],
                    ["jobs", `Jobs (${jobs.length})`, Loader2],
                    ["saved", `History & Saved (${savedAnswers.length})`, Bookmark],
                  ] as const
                ).map(([key, label, Icon]) => (
                  <button
                    key={key}
                    onClick={() => setTab(key)}
                    aria-current={tab === key ? "page" : undefined}
                    className={`inline-flex items-center gap-2 px-2 py-3 sm:px-4 text-sm font-medium border-b-2 transition ${
                      tab === key
                        ? "border-indigo-500 text-indigo-300"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    {label}
                  </button>
                ))}
              </nav>

              <div className="flex-1 p-4 sm:p-6 min-w-0 space-y-6">
                {tab === "impact" && (activeIndexId ? (
                  <ImpactView key={activeIndexId} repositoryId={selectedRepo.id} indexJobId={activeIndexId} />
                ) : <p className="text-sm text-slate-400">Index this repository to analyze its dependencies.</p>)}
                {/* Tab 1: Ask & Citations */}
                {tab === "ask" && (
                  <div className="max-w-5xl space-y-6">
                    <form onSubmit={handleQuery} className="flex flex-col sm:flex-row gap-3">
                      <input
                        aria-label="Question about the codebase"
                        type="text"
                        required
                        maxLength={2000}
                        value={question}
                        onChange={(e) => setQuestion(e.target.value)}
                        placeholder="Ask a question about this codebase..."
                        className="min-w-0 flex-1 rounded-lg bg-slate-900 border border-slate-700 px-4 py-2.5 text-sm focus:border-indigo-500"
                      />
                      <select
                        aria-label="Retrieval result limit"
                        value={topK}
                        onChange={(e) => setTopK(Number(e.target.value))}
                        className="rounded-lg bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm"
                      >
                        {[3, 5, 8, 10].map((k) => (
                          <option key={k} value={k}>
                            Top {k}
                          </option>
                        ))}
                      </select>
                      <button
                        type="submit"
                        disabled={querying || !activeIndexId || !question.trim()}
                        className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
                      >
                        {querying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
                        {querying ? "Checking evidence…" : "Ask"}
                      </button>
                    </form>

                    {!selectedRepo.active_index_job_id && (
                      <div className="rounded-lg border border-amber-800/60 bg-amber-950/30 p-4 text-sm text-amber-200 flex flex-wrap items-center justify-between gap-3">
                        <span>{activeJobId ? "Indexing is in progress. Track the job to see its current stage." : "Index this repository before asking a question."}</span>
                        <button
                          onClick={() => activeJobId ? setTab("jobs") : void handleStartJob(selectedRepo.id)}
                          disabled={jobBusy && !activeJobId}
                          className="px-3 py-1 rounded bg-amber-950 border border-amber-700 hover:bg-amber-900 text-amber-100 text-xs font-medium"
                        >
                          {activeJobId ? "View indexing job" : "Index Now"}
                        </button>
                      </div>
                    )}
                    {activeIndexId && !querying && !queryResult && (
                      <p className="text-sm text-slate-400">Ask how a symbol works or whether one symbol calls another. Use its module-qualified name when several symbols share a name.</p>
                    )}

                    {queryResult && (
                      <div className="space-y-5">
                        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <h3 className="text-sm font-semibold text-indigo-300 flex items-center gap-2">
                              <BookOpen className="h-4 w-4" /> {queryResult.evidence_status === "answered" ? "Grounded Answer"
                                : queryResult.evidence_status === "partial" ? "Partial answer" : "Evidence unavailable"}
                            </h3>
                            {queryResult.evidence_status !== "abstained" && <div className="flex flex-wrap items-center gap-2 min-w-0">
                              <input
                                aria-label="Optional saved answer title"
                                type="text"
                                maxLength={200}
                                placeholder="Optional note title..."
                                value={saveTitle}
                                onChange={(e) => setSaveTitle(e.target.value)}
                                className="rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1 text-xs"
                              />
                              <button
                                onClick={handleSaveAnswer}
                                disabled={saving || Boolean(savedNotice)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-medium text-white"
                              >
                                <Bookmark className="h-3.5 w-3.5" />
                                {saving ? "Saving..." : "Save Answer"}
                              </button>
                            </div>}
                          </div>
                          {savedNotice && <p role="status" className="text-xs text-emerald-400">{savedNotice}</p>}
                          {queryResult.claims.length > 0 && (
                            <ol className="space-y-3 text-sm text-slate-200">
                              {queryResult.claims.map((claim, index) => (
                                <li key={index} className="space-y-1 border-l border-indigo-700/60 pl-3">
                                  <p className="text-xs text-indigo-300">{claim.kind === "dependency" ? "Static graph evidence" : "Indexed source evidence"}</p>
                                  <p className="break-words font-mono">{claim.text}</p>
                                  {claim.relationship && (
                                    <p className="text-xs text-slate-400">{claim.relationship.file}:{claim.relationship.line}</p>
                                  )}
                                  {claim.citations.map((citation) => (
                                    <details key={`${citation.document_id}-${citation.line}`} className="text-xs text-slate-400">
                                      <summary className="cursor-pointer">
                                        {citation.module_qualified_name || citation.qualified_name} · {citation.file}:{citation.line}-{citation.end_line}
                                      </summary>
                                      <pre className="mt-1 overflow-x-auto text-slate-300"><code>{citation.excerpt}</code></pre>
                                    </details>
                                  ))}
                                </li>
                              ))}
                            </ol>
                          )}
                          {queryResult.unsupported.length > 0 && (
                            <ul className="space-y-2 text-sm text-amber-200">
                              {queryResult.unsupported.map((item, index) => (
                                <li key={index}><span className="font-medium">{item.question}</span> · {evidenceReasons[item.reason]}</li>
                              ))}
                            </ul>
                          )}
                        </div>

                        {queryResult.citations.length > 0 && <div className="space-y-3">
                          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                            Citations ({queryResult.citations.length})
                          </h4>
                          {queryResult.citations.map((cit) => {
                            const isPrimary = cit.document_id === queryResult.primary_citation_document_id;
                            return (
                              <div
                                key={`${cit.document_id}-${cit.line}`}
                                className={`rounded-xl border p-4 space-y-2.5 ${
                                  isPrimary
                                    ? "border-indigo-500/50 bg-indigo-950/20"
                                    : "border-slate-800 bg-slate-900/50"
                                }`}
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex flex-wrap items-center gap-2 min-w-0 break-all">
                                    {isPrimary && (
                                      <span className="px-2 py-0.5 text-[11px] font-medium rounded-full bg-indigo-600/30 text-indigo-300 border border-indigo-500/40">
                                        Primary Citation
                                      </span>
                                    )}
                                    <span className="text-sm font-medium text-slate-100">
                                      {cit.module_qualified_name || cit.qualified_name}
                                    </span>
                                    <span className="text-xs text-slate-400">
                                      {cit.file}:{cit.line}-{cit.end_line}
                                    </span>
                                    <span className="text-xs text-emerald-300">Snapshot checked</span>
                                  </div>
                                  <button
                                    onClick={() => void inspectSymbol(cit.document_id, cit.symbol_id, queryResult.index_job_id)}
                                    className="text-xs text-indigo-400 hover:text-indigo-300 inline-flex items-center gap-1"
                                  >
                                    <GitBranch className="h-3.5 w-3.5" /> Inspect Graph
                                  </button>
                                </div>
                                <SourceExcerpt citation={cit} />
                              </div>
                            );
                          })}
                        </div>}
                      </div>
                    )}
                  </div>
                )}

                {/* Tab 2: Symbols & Graph */}
                {tab === "explore" && (
                  <div className="space-y-5 max-w-6xl">
                    <form onSubmit={(event) => { event.preventDefault(); void searchSymbols(symbolQuery); }} className="flex flex-wrap gap-2">
                      <input
                        aria-label="Symbol or file path"
                        type="text"
                        maxLength={200}
                        value={symbolQuery}
                        onChange={(e) => setSymbolQuery(e.target.value)}
                        placeholder="Search symbol name or file path (e.g. dispatch_request)..."
                        className="min-w-0 flex-1 basis-44 rounded-lg bg-slate-900 border border-slate-700 px-3.5 py-2 text-sm focus:border-indigo-500"
                      />
                      <button
                        type="submit"
                        disabled={!activeIndexId || searching}
                        className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
                      >
                        {searching ? "Searching…" : "Search Symbols"}
                      </button>
                    </form>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
                      <div aria-busy={searching} className="min-w-0 rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2 max-h-[520px] overflow-y-auto">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Symbols{symbolPage ? ` (${symbolPage.total})` : ""}
                        </h3>
                        {symbols.length === 0 ? (
                          <p className="text-xs text-slate-500 py-6 text-center">
                            {!activeIndexId ? "Index this repository before searching for symbols." : searching ? "Searching the active index…" : symbolPage ? "No symbols match this search." : "Search by symbol or file, or open a graph from a citation."}
                          </p>
                        ) : (
                          symbols.map((sym) => (
                            <button
                              key={sym.document_id}
                              onClick={() => void inspectSymbol(sym.document_id, sym.symbol_id)}
                              aria-pressed={selectedCitation?.document_id === sym.document_id}
                              className="w-full text-left rounded-lg border border-slate-800 hover:border-indigo-500/50 aria-pressed:border-indigo-500 bg-slate-950/60 p-2.5 transition"
                            >
                              <div className="text-sm font-medium text-slate-200 truncate">
                                {sym.module_qualified_name || sym.qualified_name}
                              </div>
                              <div className="text-xs text-slate-400">
                                {sym.type} · {sym.file}:{sym.line}
                              </div>
                            </button>
                          ))
                        )}
                        {symbolPage && symbolPage.total > 30 && (
                          <nav aria-label="Symbol pages" className="flex flex-wrap items-center gap-2 text-xs">
                            <button className="rounded bg-slate-800 px-2 py-1" disabled={searching || symbolPage.offset === 0} onClick={() => void searchSymbols(symbolPage.query, symbolPage.offset - 30)}>Previous symbols</button>
                            <button className="rounded bg-slate-800 px-2 py-1" disabled={searching || symbolPage.offset + 30 >= symbolPage.total} onClick={() => void searchSymbols(symbolPage.query, symbolPage.offset + 30)}>Next symbols</button>
                            <span>{symbolPage.offset + 1}–{symbolPage.offset + symbols.length}</span>
                          </nav>
                        )}
                      </div>

                      <div className="min-w-0 space-y-4" aria-busy={inspecting}>
                        {inspecting && <p role="status" className="text-sm text-slate-400">Loading source and graph…</p>}
                        {selectedCitation && (
                          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
                            <div className="break-all text-sm font-medium text-indigo-300">
                              {selectedCitation.module_qualified_name || selectedCitation.qualified_name}
                            </div>
                            <div className="text-xs text-slate-400">
                              {selectedCitation.file}:{selectedCitation.line}-{selectedCitation.end_line}
                            </div>
                            <SourceExcerpt citation={selectedCitation} />
                          </div>
                        )}

                        {graph && (
                          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                                Graph Edges ({graph.total_edges} total, schema v{graph.schema_version})
                              </h3>
                              {graphSymbolId && (
                                <span className="break-all text-xs text-indigo-300">
                                  Focus: {graphName(graphSymbolId)}
                                </span>
                              )}
                            </div>
                            <div className="space-y-1.5 max-h-64 overflow-y-auto text-xs">
                              {graph.edges.length === 0 ? (
                                <p className="text-slate-500">No edges found for this symbol.</p>
                              ) : (
                                graph.edges.map((edge, idx) => (
                                  <div
                                    key={`${edge.source}-${edge.target}-${idx}`}
                                    className="rounded border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 flex flex-wrap items-center gap-1.5"
                                  >
                                    <span className="text-slate-300 font-mono break-all">
                                      {graphName(edge.source)}
                                    </span>
                                    <span className="px-1.5 py-0.5 rounded bg-indigo-950 text-indigo-300 border border-indigo-800/60">
                                      {edge.type}
                                      {edge.resolution ? ` (${edge.resolution})` : ""}
                                    </span>
                                    <span className="text-emerald-300 font-mono break-all">
                                      {graphName(edge.target)}
                                    </span>
                                    {edge.file && <span className="text-slate-400 break-all">{edge.file}{edge.line && `:${edge.line}`}</span>}
                                  </div>
                                ))
                              )}
                            </div>
                            {graph.total_edges > graph.limit && (
                              <nav aria-label="Graph pages" className="flex flex-wrap gap-2 text-xs">
                                <button className="rounded bg-slate-800 px-2 py-1" disabled={inspecting || graph.offset === 0} onClick={() => void pageGraph(graph.offset - graph.limit)}>Previous edges</button>
                                <button className="rounded bg-slate-800 px-2 py-1" disabled={inspecting || graph.offset + graph.limit >= graph.total_edges} onClick={() => void pageGraph(graph.offset + graph.limit)}>Next edges</button>
                              </nav>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {/* Tab 3: Jobs */}
                {tab === "jobs" && (
                  <div className="max-w-4xl space-y-3">
                    {selectedRepo.active_index_job_id && (
                      <button
                        onClick={() => void handleStartJob(selectedRepo.id, "full")}
                        disabled={jobBusy}
                        className="rounded bg-slate-800 px-3 py-1.5 text-xs hover:bg-slate-700 disabled:opacity-50"
                      >
                        Full rebuild
                      </button>
                    )}
                    {loadingDetails ? <p role="status" className="text-sm text-slate-400">Loading indexing jobs…</p> : jobs.length === 0 ? (
                      <p className="text-sm text-slate-500">No indexing jobs yet.</p>
                    ) : (
                      jobs.map((job) => (
                        <div
                          key={job.id}
                          className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2 text-sm font-medium">
                              {job.status === "succeeded" ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                              ) : job.status === "failed" || job.status === "cancelled" ? (
                                <XCircle className="h-4 w-4 text-rose-400" />
                              ) : (
                                <Loader2 className="h-4 w-4 text-indigo-400 animate-spin" />
                              )}
                              <span className="capitalize">{job.status}</span>
                              {job.stage !== job.status && <span className="text-xs text-slate-400">({job.stage.replaceAll("_", " ")})</span>}
                            </div>
                            <div className="flex items-center gap-3 text-xs text-slate-400">
                              <span>{job.progress}%</span>
                              {ACTIVE_STATUSES.has(job.status) && job.status !== "cancelling" && (
                                <button
                                  onClick={() => void handleCancelJob(job.id)}
                                  className="px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800 text-rose-200"
                                >
                                  Cancel
                                </button>
                              )}
                            </div>
                          </div>
                          <div role="progressbar" aria-label="Indexing progress" aria-valuenow={job.progress} aria-valuemin={0} aria-valuemax={100} className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                            <div
                              className={`h-full transition-all ${
                                job.status === "failed" ? "bg-rose-500" : "bg-indigo-500"
                              }`}
                              style={{ width: `${job.progress}%` }}
                            />
                          </div>
                          {job.stats && (
                            <div className="space-y-1 text-xs text-slate-400">
                              <p>{job.stats.mode === "full" ? "Full rebuild" : "Incremental update"} in {job.stats.duration_seconds.toFixed(2)} s
                                {job.stats.fallback_reason && " (no compatible baseline)"}
                              </p>
                              <p>{job.stats.added_files} added · {job.stats.modified_files} modified · {job.stats.deleted_files} deleted · {job.stats.renamed_files} renamed</p>
                              <p>{job.stats.reused_documents} documents reused · {job.stats.graph_files_rebuilt} graph files rebuilt</p>
                              <p>{job.stats.embeddings_enabled
                                ? `${job.stats.embedding_hits} embedding cache hits · ${job.stats.embedding_misses} generated`
                                : "Embedding cache disabled"}</p>
                            </div>
                          )}
                          {job.error && (
                            <div className="space-y-1 text-xs text-rose-300">
                              <p>{job.error.code}: {job.error.message}</p>
                              {job.error.details?.map((detail, index) => (
                                <p key={index}>{detail.location.join(" / ")}: {detail.message}</p>
                              ))}
                            </div>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}

                {/* Tab 4: History & Saved */}
                {tab === "saved" && (loadingDetails ? <p role="status" className="text-sm text-slate-400">Loading history and saved answers…</p> : (
                  <div className="max-w-5xl grid grid-cols-1 lg:grid-cols-2 gap-6">
                    <section className="space-y-3">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                        <History className="h-3.5 w-3.5" /> Query History ({history.length})
                      </h3>
                      {history.length === 0 ? (
                        <p className="text-xs text-slate-500">No queries recorded for this repository yet.</p>
                      ) : (
                        history.map((item) => (
                          <div
                            key={item.id}
                            className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5 space-y-1.5"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <p className="min-w-0 break-words text-sm font-medium text-slate-200">{item.question}</p>
                              <button
                                aria-label="Delete query history entry"
                                onClick={() => void removeRecord("query", item.id)}
                                className="text-slate-500 hover:text-rose-400"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                            <p className="text-xs text-slate-400 line-clamp-3">{item.answer}</p>
                            <div className="text-[11px] text-slate-500">
                              top_k={item.top_k} · {item.citation_count} citations
                            </div>
                          </div>
                        ))
                      )}
                    </section>

                    <section className="space-y-3">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                        <Bookmark className="h-3.5 w-3.5" /> Saved Answers ({savedAnswers.length})
                      </h3>
                      {savedAnswers.length === 0 ? (
                        <p className="text-xs text-slate-500">No saved answers yet.</p>
                      ) : (
                        savedAnswers.map((saved) => (
                          <div
                            key={saved.id}
                            className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5 space-y-2"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0 break-words">
                                <div className="text-sm font-medium text-indigo-300">
                                  {saved.title || saved.question}
                                </div>
                                {saved.title && <div className="text-xs text-slate-400">{saved.question}</div>}
                              </div>
                              <button
                                aria-label="Delete saved answer"
                                onClick={() => void removeRecord("answer", saved.id)}
                                className="text-slate-500 hover:text-rose-400"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                            <p className="text-xs text-slate-300 whitespace-pre-wrap break-words">{saved.answer}</p>
                            <div className="flex flex-wrap gap-1.5">
                              {saved.citations.map((c) => (
                                <span
                                  key={`${saved.id}-${c.document_id}`}
                                  className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-[11px] text-slate-400"
                                >
                                  {c.file}:{c.line}
                                </span>
                              ))}
                            </div>
                          </div>
                        ))
                      )}
                    </section>
                  </div>
                ))}
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
