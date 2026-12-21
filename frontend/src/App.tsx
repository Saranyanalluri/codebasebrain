import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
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

function Dashboard({ user, signOut }: { user: SignedInUser | null; signOut: () => void }) {
  const [ready, setReady] = useState<boolean | null>(null);
  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("ask");
  const [error, setError] = useState<string | null>(null);

  // Register form
  const [showRegister, setShowRegister] = useState(false);
  const [regName, setRegName] = useState("");
  const [regKind, setRegKind] = useState<"local" | "github">("local");
  const [regPath, setRegPath] = useState("flask/src/flask");
  const [regUrl, setRegUrl] = useState("https://github.com/pallets/flask");
  const [regSubdir, setRegSubdir] = useState("");
  const [registering, setRegistering] = useState(false);

  // Jobs
  const [jobs, setJobs] = useState<JobRecord[]>([]);

  // Ask
  const [question, setQuestion] = useState("How does Flask dispatch an incoming HTTP request?");
  const [topK, setTopK] = useState(5);
  const [querying, setQuerying] = useState(false);
  const [queryResult, setQueryResult] = useState<QueryResponse | null>(null);
  const [saveTitle, setSaveTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  // Explore
  const [symbolQuery, setSymbolQuery] = useState("");
  const [symbols, setSymbols] = useState<SymbolItem[]>([]);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [graphSymbolId, setGraphSymbolId] = useState<string | null>(null);

  // History & Saved
  const [history, setHistory] = useState<QueryHistoryRecord[]>([]);
  const [savedAnswers, setSavedAnswers] = useState<SavedAnswerRecord[]>([]);

  const selectedRepo = repos.find((r) => r.id === selectedId) ?? null;
  const activeIndexId = selectedRepo?.active_index_job_id ?? null;
  const indexView = useRef({ repository: selectedId, index: activeIndexId });

  const handleError = (err: unknown) => {
    if (err instanceof ApiError) {
      setError(`${err.problem.code}: ${err.problem.message}`);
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
    }
  }, []);

  const loadRepoDetails = useCallback(async (repoId: string) => {
    try {
      const [jobPage, historyPage, savedPage] = await Promise.all([
        api.listJobs(repoId, 0, 20),
        api.listQueries(repoId, 0, 20),
        api.listSavedAnswers(repoId, 0, 20),
      ]);
      setJobs(jobPage.items);
      setHistory(historyPage.items);
      setSavedAnswers(savedPage.items);
    } catch (err) {
      handleError(err);
    }
  }, []);

  useEffect(() => {
    api
      .ready()
      .then(() => setReady(true))
      .catch(() => setReady(false));
    void loadRepositories();
  }, [loadRepositories]);

  useEffect(() => {
    indexView.current = { repository: selectedId, index: activeIndexId };
    setQueryResult(null);
    setSelectedCitation(null);
    setGraph(null);
    setGraphSymbolId(null);
    setSymbols([]);
    setSavedNotice(null);
  }, [selectedId, activeIndexId]);

  useEffect(() => {
    if (!selectedId) {
      setJobs([]);
      setHistory([]);
      setSavedAnswers([]);
      return;
    }
    void loadRepoDetails(selectedId);
  }, [selectedId, loadRepoDetails]);

  // Poll active jobs
  useEffect(() => {
    if (!selectedId) return;
    const active = jobs.find((j) => ACTIVE_STATUSES.has(j.status));
    if (!active) return;
    const timer = window.setInterval(async () => {
      try {
        const updated = await api.getJob(active.id);
        setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
        if (!ACTIVE_STATUSES.has(updated.status)) {
          await loadRepositories();
          await loadRepoDetails(selectedId);
        }
      } catch (err) {
        handleError(err);
      }
    }, 500);
    return () => window.clearInterval(timer);
  }, [jobs, selectedId, loadRepositories, loadRepoDetails]);

  const handleRegister = async (e: FormEvent) => {
    e.preventDefault();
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
      setRegSubdir("");
      setShowRegister(false);
      await loadRepositories();
      setSelectedId(created.id);
    } catch (err) {
      handleError(err);
    } finally {
      setRegistering(false);
    }
  };

  const handleStartJob = async (repoId: string, mode: IndexMode = "incremental") => {
    setError(null);
    try {
      const job = await api.startJob(repoId, mode);
      if (repoId === selectedId) {
        setJobs((prev) => [job, ...prev]);
      } else {
        setJobs([job]);
        setSelectedId(repoId);
      }
      setTab("jobs");
    } catch (err) {
      handleError(err);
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

  const handleDeleteRepo = async (repoId: string) => {
    setError(null);
    try {
      await api.deleteRepository(repoId);
      await loadRepositories();
    } catch (err) {
      handleError(err);
    }
  };

  const handleQuery = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedId || !question.trim()) return;
    setError(null);
    setSavedNotice(null);
    setQuerying(true);
    try {
      const result = await api.query(selectedId, question.trim(), topK);
      if (result.repository_id !== indexView.current.repository || result.index_job_id !== indexView.current.index) return;
      setQueryResult(result);
      await loadRepoDetails(selectedId);
    } catch (err) {
      handleError(err);
    } finally {
      setQuerying(false);
    }
  };

  const handleSaveAnswer = async () => {
    if (!selectedId || !queryResult) return;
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
      setSaveTitle("");
      setSavedNotice("Saved answer & citations to catalog.");
      await loadRepoDetails(selectedId);
    } catch (err) {
      handleError(err);
    } finally {
      setSaving(false);
    }
  };

  const handleSearchSymbols = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!selectedId) return;
    setError(null);
    const view = indexView.current;
    try {
      const page = await api.searchSymbols(selectedId, symbolQuery, 0, 30);
      if (view === indexView.current) setSymbols(page.items);
    } catch (err) {
      handleError(err);
    }
  };

  const inspectSymbol = async (
    docId: number, symbolId: string | null, indexJobId = selectedRepo?.active_index_job_id,
  ) => {
    if (!selectedId) return;
    setError(null);
    setTab("explore");
    const view = indexView.current;
    try {
      const [cit, graphRes] = await Promise.all([
        api.getSymbolSource(selectedId, docId, indexJobId ?? undefined),
        api.getGraph(selectedId, symbolId ?? undefined, 0, 40),
      ]);
      if (view !== indexView.current) return;
      if (indexJobId && graphRes.index_job_id !== indexJobId) {
        throw new Error("The index changed. Run the query or symbol search again.");
      }
      setSelectedCitation(cit);
      setGraph(graphRes);
      setGraphSymbolId(symbolId);
    } catch (err) {
      handleError(err);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800 bg-slate-900/70 backdrop-blur px-6 py-3 flex items-center justify-between">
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
          <span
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
        </div>
      </header>

      {error && (
        <div className="bg-rose-950/70 border-b border-rose-800 px-6 py-2.5 text-sm text-rose-200 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-rose-300 hover:text-white text-xs underline">
            Dismiss
          </button>
        </div>
      )}

      <div className="flex-1 flex flex-col lg:flex-row">
        {/* Sidebar: Repositories */}
        <aside className="w-full lg:w-80 border-b lg:border-b-0 lg:border-r border-slate-800 bg-slate-900/40 p-4 flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Repositories</h2>
            <button
              onClick={() => setShowRegister((v) => !v)}
              className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-500 text-white transition"
            >
              <Plus className="h-3.5 w-3.5" /> Register
            </button>
          </div>

          {showRegister && (
            <form onSubmit={handleRegister} className="bg-slate-900 border border-slate-800 rounded-lg p-3 space-y-2.5">
              <input
                type="text"
                required
                placeholder="Repository name (e.g. Flask)"
                value={regName}
                onChange={(e) => setRegName(e.target.value)}
                className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm focus:outline-none focus:border-indigo-500"
              />
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                <button
                  type="button"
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
                <input
                  type="text"
                  required
                  placeholder="Relative path under local_root"
                  value={regPath}
                  onChange={(e) => setRegPath(e.target.value)}
                  className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                />
              ) : (
                <>
                  <input
                    type="url"
                    required
                    placeholder="https://github.com/owner/repo"
                    value={regUrl}
                    onChange={(e) => {
                      const url = e.target.value;
                      if (url.trim() !== regUrl.trim()) setRegSubdir("");
                      setRegUrl(url);
                    }}
                    className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                  />
                  <input
                    type="text"
                    placeholder="Subdirectory (optional, blank indexes the whole repo)"
                    value={regSubdir}
                    onChange={(e) => setRegSubdir(e.target.value)}
                    className="w-full rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500"
                  />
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
            {repos.length === 0 ? (
              <p className="text-xs text-slate-500 py-4 text-center">
                No repositories registered yet. Click Register to add one.
              </p>
            ) : (
              repos.map((repo) => {
                const isSelected = repo.id === selectedId;
                return (
                  <div
                    key={repo.id}
                    onClick={() => setSelectedId(repo.id)}
                    className={`cursor-pointer rounded-lg border p-3 transition ${
                      isSelected
                        ? "bg-indigo-950/30 border-indigo-500/60"
                        : "bg-slate-900/60 border-slate-800 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 font-medium text-sm truncate">
                          <FolderGit2 className="h-4 w-4 text-indigo-400 shrink-0" />
                          <span className="truncate">{repo.name}</span>
                        </div>
                        <p className="text-xs text-slate-400 truncate mt-0.5">
                          {repo.source.kind === "local" ? repo.source.path : repo.source.url}
                        </p>
                      </div>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDeleteRepo(repo.id);
                        }}
                        title="Delete repository"
                        className="text-slate-500 hover:text-rose-400 p-1"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <div className="mt-2.5 flex items-center justify-between text-xs text-slate-400">
                      <span>
                        {repo.active_index_job_id
                          ? `${repo.document_count} docs · ${repo.edge_count} edges`
                          : "Not indexed"}
                      </span>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleStartJob(repo.id);
                        }}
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
        <main className="flex-1 flex flex-col min-w-0">
          {!selectedRepo ? (
            <div className="flex-1 flex items-center justify-center p-8 text-center text-slate-500">
              <div>
                <Sparkles className="h-10 w-10 mx-auto mb-3 text-slate-600" />
                <p className="text-sm">Select or register a Python repository to begin indexing and querying.</p>
              </div>
            </div>
          ) : (
            <>
              {/* Tabs */}
              <div className="border-b border-slate-800 px-6 flex flex-wrap items-center gap-1 bg-slate-900/30">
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
                    className={`inline-flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition ${
                      tab === key
                        ? "border-indigo-500 text-indigo-300"
                        : "border-transparent text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    {label}
                  </button>
                ))}
              </div>

              <div className="flex-1 p-6 overflow-y-auto space-y-6">
                {tab === "impact" && (activeIndexId ? (
                  <ImpactView key={activeIndexId} repositoryId={selectedRepo.id} indexJobId={activeIndexId} />
                ) : <p className="text-sm text-slate-400">Index this repository to analyze its dependencies.</p>)}
                {/* Tab 1: Ask & Citations */}
                {tab === "ask" && (
                  <div className="max-w-5xl space-y-6">
                    <form onSubmit={handleQuery} className="flex flex-col sm:flex-row gap-3">
                      <input
                        type="text"
                        value={question}
                        onChange={(e) => setQuestion(e.target.value)}
                        placeholder="Ask a question about this codebase..."
                        className="flex-1 rounded-lg bg-slate-900 border border-slate-700 px-4 py-2.5 text-sm focus:outline-none focus:border-indigo-500"
                      />
                      <select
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
                        disabled={querying || !selectedRepo.active_index_job_id}
                        className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
                      >
                        {querying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
                        Ask
                      </button>
                    </form>

                    {!selectedRepo.active_index_job_id && (
                      <div className="rounded-lg border border-amber-800/60 bg-amber-950/30 p-4 text-sm text-amber-200 flex items-center justify-between">
                        <span>This repository has no active index yet. Start an indexing job first.</span>
                        <button
                          onClick={() => void handleStartJob(selectedRepo.id)}
                          className="px-3 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white text-xs font-medium"
                        >
                          Index Now
                        </button>
                      </div>
                    )}

                    {queryResult && (
                      <div className="space-y-5">
                        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <h3 className="text-sm font-semibold text-indigo-300 flex items-center gap-2">
                              <BookOpen className="h-4 w-4" /> {queryResult.evidence_status === "answered" ? "Grounded Answer"
                                : queryResult.evidence_status === "partial" ? "Partial answer" : "Evidence unavailable"}
                            </h3>
                            {queryResult.evidence_status !== "abstained" && <div className="flex items-center gap-2">
                              <input
                                type="text"
                                placeholder="Optional note title..."
                                value={saveTitle}
                                onChange={(e) => setSaveTitle(e.target.value)}
                                className="rounded-md bg-slate-950 border border-slate-700 px-2.5 py-1 text-xs"
                              />
                              <button
                                onClick={handleSaveAnswer}
                                disabled={saving}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-medium text-white"
                              >
                                <Bookmark className="h-3.5 w-3.5" />
                                {saving ? "Saving..." : "Save Answer"}
                              </button>
                            </div>}
                          </div>
                          {savedNotice && <p className="text-xs text-emerald-400">{savedNotice}</p>}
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
                                  <div className="flex items-center gap-2">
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
                                <pre className="text-xs bg-slate-950 border border-slate-800 rounded-lg p-3 overflow-x-auto text-slate-300">
                                  <code>{cit.excerpt}</code>
                                </pre>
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
                    <form onSubmit={handleSearchSymbols} className="flex gap-2">
                      <input
                        type="text"
                        value={symbolQuery}
                        onChange={(e) => setSymbolQuery(e.target.value)}
                        placeholder="Search symbol name or file path (e.g. dispatch_request)..."
                        className="flex-1 rounded-lg bg-slate-900 border border-slate-700 px-3.5 py-2 text-sm focus:outline-none focus:border-indigo-500"
                      />
                      <button
                        type="submit"
                        disabled={!selectedRepo.active_index_job_id}
                        className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
                      >
                        Search Symbols
                      </button>
                    </form>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2 max-h-[520px] overflow-y-auto">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Symbols ({symbols.length})
                        </h3>
                        {symbols.length === 0 ? (
                          <p className="text-xs text-slate-500 py-6 text-center">
                            Run a symbol search or click Inspect Graph from a citation.
                          </p>
                        ) : (
                          symbols.map((sym) => (
                            <button
                              key={sym.document_id}
                              onClick={() => void inspectSymbol(sym.document_id, sym.symbol_id)}
                              className="w-full text-left rounded-lg border border-slate-800 hover:border-indigo-500/50 bg-slate-950/60 p-2.5 transition"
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
                      </div>

                      <div className="space-y-4">
                        {selectedCitation && (
                          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
                            <div className="text-sm font-medium text-indigo-300">
                              {selectedCitation.module_qualified_name || selectedCitation.qualified_name}
                            </div>
                            <div className="text-xs text-slate-400">
                              {selectedCitation.file}:{selectedCitation.line}-{selectedCitation.end_line}
                            </div>
                            <pre className="text-xs bg-slate-950 border border-slate-800 rounded-lg p-3 overflow-x-auto text-slate-300 max-h-56">
                              <code>{selectedCitation.excerpt}</code>
                            </pre>
                          </div>
                        )}

                        {graph && (
                          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-3">
                            <div className="flex items-center justify-between">
                              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                                Graph Edges ({graph.total_edges} total, schema v{graph.schema_version})
                              </h3>
                              {graphSymbolId && (
                                <span className="text-[11px] text-indigo-300 truncate max-w-[240px]">
                                  Focus: {graphSymbolId}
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
                                    <span className="text-slate-300 font-mono truncate max-w-[180px]">
                                      {edge.source}
                                    </span>
                                    <span className="px-1.5 py-0.5 rounded bg-indigo-950 text-indigo-300 border border-indigo-800/60">
                                      {edge.type}
                                      {edge.resolution ? ` (${edge.resolution})` : ""}
                                    </span>
                                    <span className="text-emerald-300 font-mono truncate max-w-[180px]">
                                      {edge.target}
                                    </span>
                                  </div>
                                ))
                              )}
                            </div>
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
                        disabled={jobs.some((job) => ACTIVE_STATUSES.has(job.status))}
                        className="rounded bg-slate-800 px-3 py-1.5 text-xs hover:bg-slate-700 disabled:opacity-50"
                      >
                        Full rebuild
                      </button>
                    )}
                    {jobs.length === 0 ? (
                      <p className="text-sm text-slate-500">No indexing jobs yet.</p>
                    ) : (
                      jobs.map((job) => (
                        <div
                          key={job.id}
                          className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2"
                        >
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2 text-sm font-medium">
                              {job.status === "succeeded" ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                              ) : job.status === "failed" || job.status === "cancelled" ? (
                                <XCircle className="h-4 w-4 text-rose-400" />
                              ) : (
                                <Loader2 className="h-4 w-4 text-indigo-400 animate-spin" />
                              )}
                              <span className="capitalize">{job.status}</span>
                              <span className="text-xs text-slate-400">({job.stage})</span>
                            </div>
                            <div className="flex items-center gap-3 text-xs text-slate-400">
                              <span>{job.progress}%</span>
                              {ACTIVE_STATUSES.has(job.status) && (
                                <button
                                  onClick={() => void handleCancelJob(job.id)}
                                  className="px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800 text-rose-200"
                                >
                                  Cancel
                                </button>
                              )}
                            </div>
                          </div>
                          <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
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
                {tab === "saved" && (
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
                              <p className="text-sm font-medium text-slate-200">{item.question}</p>
                              <button
                                onClick={async () => {
                                  await api.deleteQuery(item.id);
                                  await loadRepoDetails(selectedRepo.id);
                                }}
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
                              <div>
                                <div className="text-sm font-medium text-indigo-300">
                                  {saved.title || saved.question}
                                </div>
                                {saved.title && <div className="text-xs text-slate-400">{saved.question}</div>}
                              </div>
                              <button
                                onClick={async () => {
                                  await api.deleteSavedAnswer(saved.id);
                                  await loadRepoDetails(selectedRepo.id);
                                }}
                                className="text-slate-500 hover:text-rose-400"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                            <p className="text-xs text-slate-300 whitespace-pre-wrap">{saved.answer}</p>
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
                )}
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
