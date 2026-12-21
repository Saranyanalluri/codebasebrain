import { FormEvent, useEffect, useState } from "react";
import { ApiError, api } from "./api";
import type { GraphNode, ImpactChanges, ImpactResult, ImpactTarget, SymbolItem } from "./types";

const field = "max-w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm";
const button = "rounded bg-slate-800 px-3 py-2 text-sm hover:bg-slate-700 disabled:opacity-50";
const classifications = {
  direct_caller: "Direct caller",
  transitive_caller: "Transitive caller",
  static_dependency: "Static dependency",
  potential_impact: "Potential impact",
};

function name(symbol: GraphNode | SymbolItem) {
  return symbol.module_qualified_name || symbol.qualified_name;
}

function errorMessage(error: unknown) {
  if (error instanceof ApiError) return error.problem.message;
  return error instanceof Error ? error.message : "Impact analysis could not complete.";
}

function RoleLabels({ target }: { target: ImpactTarget }) {
  return target.roles.map((role, index) => (
    <span key={`${role.kind}-${role.line}-${index}`} className="rounded bg-slate-800 px-1.5 py-0.5 text-xs text-slate-300">
      Potential {role.kind}: {role.label} ({target.symbol.file}:{role.line})
    </span>
  ));
}

export function ImpactView({ repositoryId, indexJobId }: { repositoryId: string; indexJobId: string }) {
  const [mode, setMode] = useState<"changes" | "symbol">("changes");
  const [offset, setOffset] = useState(0);
  const [changes, setChanges] = useState<ImpactChanges | null>(null);
  const [loadingChanges, setLoadingChanges] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const [symbols, setSymbols] = useState<SymbolItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [selection, setSelection] = useState<{ target: { symbol_id: string } | { change_id: number }; label: string } | null>(null);
  const [depth, setDepth] = useState(4);
  const [limit, setLimit] = useState(30);
  const [relation, setRelation] = useState<"all" | "callers">("all");
  const [result, setResult] = useState<ImpactResult | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (mode !== "changes") return;
    let active = true;
    setChanges(null);
    setLoadingChanges(true);
    setError("");
    api.impactChanges(repositoryId, indexJobId, offset)
      .then((page) => { if (active) setChanges(page); })
      .catch((err) => { if (active) setError(errorMessage(err)); })
      .finally(() => { if (active) setLoadingChanges(false); });
    return () => { active = false; };
  }, [repositoryId, indexJobId, mode, offset, attempt]);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (searching || analyzing) return;
    setSearching(true);
    setError("");
    try {
      const page = await api.searchSymbols(repositoryId, query.trim(), 0, 20);
      setSymbols(page.items.filter((symbol) => symbol.symbol_id));
      setSearched(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSearching(false);
    }
  }

  async function analyze(event: FormEvent) {
    event.preventDefault();
    if (!selection || analyzing) return;
    setAnalyzing(true);
    setResult(null);
    setError("");
    try {
      setResult(await api.analyzeImpact(repositoryId, indexJobId, selection.target, depth, limit, relation));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setAnalyzing(false);
    }
  }

  function select(target: NonNullable<typeof selection>["target"], label: string) {
    setSelection({ target, label });
    setResult(null);
  }

  return (
    <section className="max-w-5xl space-y-5">
      <h2 className="text-base font-semibold">Code change impact</h2>
      <div className="flex flex-wrap gap-2">
        {([['changes', 'Latest changes'], ['symbol', 'Find a symbol']] as const).map(([key, label]) => (
          <button key={key} type="button" disabled={analyzing} aria-pressed={mode === key}
            className={`${button} aria-pressed:bg-indigo-700`}
            onClick={() => { setMode(key); setSelection(null); setResult(null); setError(""); }}>
            {label}
          </button>
        ))}
      </div>
      {mode === "changes" ? (
        <div className="space-y-2">
          {loadingChanges ? <p role="status" className="text-sm text-slate-400">Loading changes…</p> : changes && (
            !changes.baseline_available ? <p className="text-sm text-slate-400">Changes appear after indexing two snapshots with impact data.</p> : changes.total === 0 ? (
              <p className="text-sm text-slate-400">No symbol changes detected in the latest update.</p>
            ) : (
              <>
                <p className="text-sm text-slate-400">{changes.total} changed symbols · {changes.source === "git_diff" ? "Git diff and symbol comparison" : "Snapshot comparison"}</p>
                <ul className="space-y-1">
                  {changes.items.map((change) => {
                    const symbol = change.after || change.before;
                    if (!symbol) return null;
                    return <li key={change.id}>
                      <button type="button" className={`${button} text-left break-all aria-pressed:ring-1 aria-pressed:ring-indigo-400`} disabled={analyzing}
                        aria-pressed={selection !== null && "change_id" in selection.target && selection.target.change_id === change.id}
                        onClick={() => select({ change_id: change.id }, name(symbol))}>
                        <span className="capitalize text-indigo-300">{change.kind}</span> {name(symbol)} · {symbol.file}:{symbol.line}
                        {change.kind === "renamed" && change.before && ` · previous ${name(change.before)} (${change.before.file})`}
                      </button>
                    </li>;
                  })}
                </ul>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={button} disabled={offset === 0 || analyzing} onClick={() => setOffset(offset - 20)}>Previous changes</button>
                  <button type="button" className={button} disabled={offset + 20 >= changes.total || analyzing} onClick={() => setOffset(offset + 20)}>Next changes</button>
                </div>
              </>
            )
          )}
          {!loadingChanges && !changes && error && <button type="button" className={button} onClick={() => setAttempt((value) => value + 1)}>Retry loading changes</button>}
        </div>
      ) : (
        <div className="space-y-2">
          <form onSubmit={search} className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-sm">Symbol name or file
              <input className={field} value={query} maxLength={200} onChange={(event) => setQuery(event.target.value)} />
            </label>
            <button className={button} disabled={searching || analyzing}>{searching ? "Searching…" : "Search symbols"}</button>
          </form>
          {!searching && searched && symbols.length === 0 && <p role="status" className="text-sm text-slate-400">No symbols found.</p>}
          <ul className="space-y-1">
            {symbols.map((symbol) => <li key={symbol.document_id}>
              <button type="button" className={`${button} text-left break-all aria-pressed:ring-1 aria-pressed:ring-indigo-400`} disabled={analyzing}
                aria-pressed={selection !== null && "symbol_id" in selection.target && selection.target.symbol_id === symbol.symbol_id}
                onClick={() => symbol.symbol_id && select({ symbol_id: symbol.symbol_id }, name(symbol))}>
                {name(symbol)} · {symbol.file}:{symbol.line}
              </button>
            </li>)}
          </ul>
        </div>
      )}
      <form onSubmit={analyze} className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm">Dependencies
          <select className={field} disabled={analyzing} value={relation} onChange={(event) => setRelation(event.target.value === "callers" ? "callers" : "all")}>
            <option value="all">All reverse dependencies</option><option value="callers">Callers only</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">Depth
          <input className={`${field} w-20`} type="number" required disabled={analyzing} min={1} max={10} value={depth} onChange={(event) => setDepth(event.target.valueAsNumber || 0)} />
        </label>
        <label className="flex flex-col gap-1 text-sm">Result limit
          <input className={`${field} w-20`} type="number" required disabled={analyzing} min={1} max={100} value={limit} onChange={(event) => setLimit(event.target.valueAsNumber || 0)} />
        </label>
        <button className={`${button} bg-indigo-700`} disabled={!selection || analyzing}>{analyzing ? "Analyzing…" : "Analyze impact"}</button>
      </form>
      {selection && <p className="break-words text-sm text-slate-300">Selected: {selection.label}</p>}
      {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
      {result && (
        <div className="space-y-3">
          <h2 className="text-sm font-semibold">Impact results</h2>
          <p className="text-sm text-slate-400">Static relationships come from indexed code. Potential impacts and entry-point labels are inferences. Previous-snapshot evidence is historical.</p>
          {result.targets.map((target) => <div key={target.snapshot} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="capitalize text-slate-400">{target.snapshot}</span> {name(target.symbol)} · {target.symbol.file}:{target.symbol.line}
            <RoleLabels target={target} />
          </div>)}
          {result.recursive && <p className="text-sm text-slate-400">The target participates in a static call cycle.</p>}
          {result.truncated && <p className="text-sm text-amber-300">Some paths exceed the selected limits.</p>}
          {result.affected.length === 0 && <p className="text-sm text-slate-400">No dependent symbols were found within the selected scope.</p>}
          {result.affected.map((item) => (
            <details key={`${item.snapshot}-${item.symbol.symbol_id}`} className="rounded border border-slate-800 bg-slate-900/60 p-3">
              <summary className="cursor-pointer break-words text-sm">
                <strong>{name(item.symbol)}</strong> · {classifications[item.classification]} · {item.evidence} · {item.snapshot}
              </summary>
              <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-400">
                {item.symbol.file}:{item.symbol.line}<RoleLabels target={item} />
              </div>
              <ol className="mt-2 space-y-2 text-sm text-slate-300">
                {item.path.map((step, index) => <li key={index} className="break-words">
                  {name(step.dependent)} → {step.relation.toLowerCase().replaceAll("_", " ")} → {name(step.dependency)}
                  <span className="block text-xs text-slate-400">{step.evidence} · {step.file}:{step.line}{step.resolution && ` · ${step.resolution}`}</span>
                </li>)}
              </ol>
            </details>
          ))}
          <details className="rounded border border-slate-800 p-3">
            <summary className="cursor-pointer text-sm">Unresolved and dynamic references ({result.unresolved.length})</summary>
            <p className="mt-2 text-xs text-slate-400">
              The analyzer leaves unknown targets unlinked. {result.unresolved_incomplete && "Some references are outside the available evidence or limits."}
            </p>
            <ul className="mt-2 space-y-1 text-xs text-slate-300">
              {result.unresolved.map((site, index) => <li key={index} className="break-words">
                {site.kind.replaceAll("_", " ")} · {site.expression} · {site.file}:{site.line} ({site.snapshot})
              </li>)}
            </ul>
          </details>
        </div>
      )}
    </section>
  );
}
