// app/components/bulk-fix-import.jsx
import { useCallback, useEffect, useRef, useState } from "react";
import { useFetcher } from "react-router";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  Upload,
  X,
} from "lucide-react";

const ROUTE = "/app/bulk-fix";
const MAX_BYTES = 5 * 1024 * 1024;

const isActive = (job) => !!job && (job.status === "queued" || job.status === "running");

const detailOf = (data, fallback) =>
  data && typeof data.detail === "string" ? data.detail : fallback;

function downloadCsv(filename, text) {
  const body = text.startsWith("\ufeff") ? text : "\ufeff" + text;
  const url = URL.createObjectURL(new Blob([body], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const STATUS_TEXT = {
  queued: "Starting…",
  running: "Applying fixes…",
  completed: "Import completed",
  completed_with_errors: "Completed with some errors",
  failed: "Import failed",
  cancelled: "Import cancelled",
  interrupted: "Import interrupted",
};

/* -------------------------------------------------------------------------- */
/* Shared job hook: state lives on the server, so it survives page changes     */
/* -------------------------------------------------------------------------- */

export function useBulkFixJob({ onFinished } = {}) {
  const fetcher = useFetcher();
  const { load } = fetcher;
  const [job, setJob] = useState(null);
  const previous = useRef(null);

  const refresh = useCallback(() => load(`${ROUTE}?intent=active`), [load]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (fetcher.state === "idle" && fetcher.data && "job" in fetcher.data) {
      setJob(fetcher.data.job);
    }
  }, [fetcher.state, fetcher.data]);

  useEffect(() => {
    if (!isActive(job)) return undefined;
    const timer = setInterval(refresh, 1500);
    return () => clearInterval(timer);
  }, [job?.job_id, job?.status, refresh]);

  useEffect(() => {
    if (isActive(previous.current) && job && !isActive(job)) onFinished?.(job);
    previous.current = job;
  }, [job]); // eslint-disable-line react-hooks/exhaustive-deps

  return { job, setJob, refresh };
}

function ProgressBar({ job }) {
  const pct = job.total ? Math.min(100, Math.round((job.processed / job.total) * 100)) : 0;
  return (
    <div>
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--app-bg)]">
        <div
          className="h-full rounded-full bg-[var(--app-green)] transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="mt-1.5 flex items-center justify-between text-[11px] text-[var(--app-muted)]">
        <span>
          {job.processed} / {job.total} fixes · {job.succeeded} saved · {job.failed} failed
        </span>
        <span className="font-bold text-[var(--app-text)]">{pct}%</span>
      </div>
    </div>
  );
}

/** Slim banner. Drop it in app.jsx to show progress on every page of the app. */
export function BulkFixBanner() {
  const { job } = useBulkFixJob();
  if (!isActive(job)) return null;
  return (
    <div className="border-b border-[var(--app-border)] bg-white px-5 py-2.5 md:px-8">
      <div className="mx-auto flex max-w-6xl items-center gap-3">
        <Loader2 size={15} className="shrink-0 animate-spin text-[var(--app-green)]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-bold text-[var(--app-text)]">
            Bulk import running — {job.current || "preparing"}
          </p>
          <ProgressBar job={job} />
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Fill-in guide                                                              */
/* -------------------------------------------------------------------------- */

const GUIDE = [
  ["Product URL / type / title", "new_value"],
  ["Description / product claim", "new_value = the COMPLETE new description (replaces the old one)"],
  ["Attributes", "attribute_name + attribute_type + new_value. Copy a row to add more"],
  ["Option name", "new_value = what the values describe (Size, Color…)"],
  ["SKU / Price / GTIN / MPN", "new_value on each variant row"],
  ["Option values", "new_value for each option of each variant"],
  ["Product image", "new_value on the URL row (https) and on the alt text row"],
  ["Image alt text", "new_value on every listed image of a product"],
  ["Age and warning", "new_value on the age row and/or the warning row"],
];

/* -------------------------------------------------------------------------- */
/* Main                                                                       */
/* -------------------------------------------------------------------------- */

export default function BulkFixImport({ onFinished, className = "" }) {
  const { job, setJob } = useBulkFixJob({ onFinished });

  const [open, setOpen] = useState(false);
  const [file, setFile] = useState(null);
  const [csvText, setCsvText] = useState("");
  const [fileError, setFileError] = useState("");
  const [preview, setPreview] = useState(null);
  const [approved, setApproved] = useState(false);
  const [showGuide, setShowGuide] = useState(false);
  const inputRef = useRef(null);

  const tpl = useFetcher();
  const pv = useFetcher();
  const st = useFetcher();
  const cx = useFetcher();
  const rp = useFetcher();

  const running = isActive(job);

  // template + report downloads
  useEffect(() => {
    if (tpl.state === "idle" && tpl.data?.csv) downloadCsv(tpl.data.filename, tpl.data.csv);
  }, [tpl.state, tpl.data]);
  useEffect(() => {
    if (rp.state === "idle" && rp.data?.csv) downloadCsv(rp.data.filename, rp.data.csv);
  }, [rp.state, rp.data]);

  // preview result
  useEffect(() => {
    if (pv.state === "idle" && pv.data) setPreview(pv.data.detail ? null : pv.data);
  }, [pv.state, pv.data]);

  // start / cancel result
  useEffect(() => {
    if (st.state === "idle" && st.data?.job) {
      setJob(st.data.job);
      resetFile();
    }
  }, [st.state, st.data]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (cx.state === "idle" && cx.data?.job) setJob(cx.data.job);
  }, [cx.state, cx.data, setJob]);

  function resetFile() {
    setFile(null);
    setCsvText("");
    setPreview(null);
    setApproved(false);
    setFileError("");
    if (inputRef.current) inputRef.current.value = "";
  }

  const post = (fetcher, body) =>
    fetcher.submit(body, { method: "post", action: ROUTE, encType: "application/json" });

  const onPick = async (event) => {
    const picked = event.target.files?.[0];
    setPreview(null);
    setApproved(false);
    setFileError("");
    if (!picked) return;
    if (picked.size > MAX_BYTES) {
      setFileError("File is too large (max 5 MB).");
      return;
    }
    const text = await picked.text();
    setFile(picked);
    setCsvText(text);
    post(pv, { intent: "preview", csv_text: text });
  };

  const startImport = () =>
    post(st, {
      intent: "start",
      csv_text: csvText,
      filename: file?.name,
      merchant_approved: true,
    });

  const previewError = pv.data?.detail ? detailOf(pv.data, "Could not read this file.") : fileError;
  const startError = st.data?.detail;
  const canStart = approved && preview?.tasks > 0 && st.state === "idle";
  const failures = (job?.results || []).filter((r) => r.status === "failed").slice(0, 50);

  return (
    <>
      <div className={`inline-flex items-center gap-3 ${className}`}>
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-md border border-[var(--app-green)] px-3 py-1.5 text-xs font-bold text-[var(--app-green)] transition-colors hover:bg-green-50"
        >
          {running ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
          {running ? `Importing… ${job.total ? Math.round((job.processed / job.total) * 100) : 0}%` : "Import fixes"}
        </button>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-[var(--app-border)] bg-white p-6 shadow-xl">
            <div className="mb-4 flex items-start justify-between gap-4">
              <div>
                <h2 className="text-base font-extrabold text-[var(--app-text)]">Bulk import fixes</h2>
                <p className="mt-1 text-xs text-[var(--app-muted)]">
                  Download the template, fill in the values, upload it, and approve once. All fixes are applied in the background.
                </p>
              </div>
              <button type="button" onClick={() => setOpen(false)} aria-label="Close" className="text-[var(--app-muted)] hover:text-[var(--app-text)]">
                <X size={18} />
              </button>
            </div>

            {running ? (
              <div className="space-y-4 rounded-xl border border-[var(--app-border)] bg-[var(--app-bg)] p-4">
                <div className="flex items-center gap-2">
                  <Loader2 size={16} className="animate-spin text-[var(--app-green)]" />
                  <p className="text-sm font-bold text-[var(--app-text)]">{STATUS_TEXT[job.status]}</p>
                </div>
                <ProgressBar job={job} />
                {job.current && <p className="truncate text-[11px] text-[var(--app-muted)]">Now: {job.current}</p>}
                <p className="text-[11px] text-[var(--app-muted)]">
                  You can close this window or leave the page. Progress is saved on the server and shows here for anyone using this store.
                </p>
                <button
                  type="button"
                  disabled={cx.state !== "idle"}
                  onClick={() => post(cx, { intent: "cancel", job_id: job.job_id })}
                  className="rounded-md border border-red-200 px-3 py-1.5 text-xs font-bold text-red-700 hover:bg-red-50 disabled:opacity-50"
                >
                  Cancel import
                </button>
              </div>
            ) : (
              <div className="space-y-5">
                {job && (
                  <div className="rounded-xl border border-[var(--app-border)] bg-[var(--app-bg)] p-4">
                    <div className="flex items-center justify-between gap-3">
                      <p className="flex items-center gap-2 text-xs font-bold text-[var(--app-text)]">
                        {job.status === "completed" ? (
                          <CheckCircle2 size={15} className="text-[var(--app-green)]" />
                        ) : (
                          <AlertTriangle size={15} className="text-orange-600" />
                        )}
                        Last import: {STATUS_TEXT[job.status] || job.status}
                      </p>
                      <button
                        type="button"
                        onClick={() => rp.load(`${ROUTE}?intent=report&job_id=${job.job_id}`)}
                        className="text-[11px] font-semibold text-[var(--app-muted)] underline"
                      >
                        Download report
                      </button>
                    </div>
                    <p className="mt-1 text-[11px] text-[var(--app-muted)]">
                      {job.filename} · {job.succeeded} saved · {job.failed} failed
                    </p>
                    {job.message && <p className="mt-1 text-[11px] text-orange-800">{job.message}</p>}
                    {failures.length > 0 && (
                      <ul className="mt-2 max-h-32 space-y-1 overflow-y-auto text-[11px] text-red-700">
                        {failures.map((r, i) => (
                          <li key={i}>
                            Row {r.rows.join(", ")} · {r.fix}
                            {r.product_title ? ` · ${r.product_title}` : ""}: {r.message}
                          </li>
                        ))}
                      </ul>
                    )}
                    {job.status !== "failed" && (
                      <p className="mt-2 text-[11px] text-[var(--app-muted)]">Re-run the audit to confirm the fixes.</p>
                    )}
                  </div>
                )}

                {/* Step 1 */}
                <div>
                  <p className="text-xs font-bold text-[var(--app-text)]">1. Download the template</p>
                  <div className="mt-2">
                    <button
                      type="button"
                      onClick={() => tpl.load(`${ROUTE}?intent=template`)}
                      disabled={tpl.state !== "idle"}
                      className="inline-flex items-center gap-1.5 rounded-md border border-[var(--app-border)] px-3 py-1.5 text-xs font-bold text-[var(--app-text)] hover:bg-[var(--app-bg)] disabled:opacity-50"
                    >
                      {tpl.state !== "idle" ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                      Download template (.csv)
                    </button>
                  </div>
                  {tpl.data?.detail && <p className="mt-1 text-[11px] text-red-600">{tpl.data.detail}</p>}
                  <button
                    type="button"
                    onClick={() => setShowGuide((v) => !v)}
                    className="mt-2 text-[11px] font-semibold text-[var(--app-muted)] underline"
                  >
                    {showGuide ? "Hide" : "How to fill it in"}
                  </button>
                  {showGuide && (
                    <div className="mt-2 rounded-md border border-[var(--app-border)] bg-[var(--app-bg)] p-3 text-[11px] leading-relaxed text-[var(--app-muted)]">
                      <ul className="space-y-1">
                        {GUIDE.map(([name, how]) => (
                          <li key={name}>
                            <span className="font-semibold text-[var(--app-text)]">{name}:</span> {how}
                          </li>
                        ))}
                      </ul>
                      <p className="mt-2">
                        Fill <span className="font-mono">new_value</span> only. Leave a row blank to skip it. Do not change the{" "}
                        <span className="font-mono">ref</span> column. Open in Excel/Sheets and save as CSV.
                      </p>
                    </div>
                  )}
                </div>

                {/* Step 2 */}
                <div>
                  <p className="text-xs font-bold text-[var(--app-text)]">2. Upload the filled file</p>
                  <label className="mt-2 flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-[var(--app-border)] px-3 py-4 text-xs text-[var(--app-muted)] hover:bg-[var(--app-bg)]">
                    <FileSpreadsheet size={16} />
                    <span className="truncate">{file ? file.name : "Choose a .csv file"}</span>
                    <input ref={inputRef} type="file" accept=".csv,text/csv" onChange={onPick} className="hidden" />
                  </label>
                  {pv.state !== "idle" && (
                    <p className="mt-2 flex items-center gap-2 text-[11px] text-[var(--app-muted)]">
                      <Loader2 size={12} className="animate-spin" /> Checking file…
                    </p>
                  )}
                  {previewError && <p className="mt-2 text-[11px] text-red-600">{previewError}</p>}
                </div>

                {/* Step 3 */}
                {preview && pv.state === "idle" && (
                  <div className="space-y-3">
                    <p className="text-xs font-bold text-[var(--app-text)]">3. Review and approve</p>
                    <div className="rounded-lg border border-[var(--app-border)] p-3 text-xs text-[var(--app-text)]">
                      <p>
                        <span className="font-extrabold text-[var(--app-green)]">{preview.tasks}</span> fixes ready across{" "}
                        <span className="font-bold">{preview.products}</span> products ·{" "}
                        {preview.skipped_rows} rows skipped (blank/unchanged) ·{" "}
                        <span className={preview.error_count ? "font-bold text-red-600" : ""}>{preview.error_count} rows with errors</span>
                      </p>
                      {Object.keys(preview.by_fix).length > 0 && (
                        <p className="mt-1.5 text-[11px] text-[var(--app-muted)]">
                          {Object.entries(preview.by_fix).map(([k, v]) => `${k}: ${v}`).join(" · ")}
                        </p>
                      )}
                      {preview.errors.length > 0 && (
                        <div className="mt-2">
                          <p className="text-[11px] font-bold text-red-700">Rows with errors are skipped and reported:</p>
                          <ul className="mt-1 max-h-32 space-y-1 overflow-y-auto text-[11px] text-red-700">
                            {preview.errors.map((e, i) => (
                              <li key={i}>Row {e.row}: {e.message}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>

                    <label className="flex items-start gap-2 text-[11px] text-[var(--app-text)]">
                      <input type="checkbox" className="mt-0.5" checked={approved} onChange={(e) => setApproved(e.target.checked)} />
                      I have reviewed this file and approve saving all {preview.tasks} changes to my store. Changes such as URL handles and descriptions replace the current values.
                    </label>

                    {startError && <p className="text-[11px] text-red-600">{startError}</p>}

                    <button
                      type="button"
                      onClick={startImport}
                      disabled={!canStart}
                      className="rounded-md bg-[var(--app-green)] px-4 py-2 text-xs font-bold text-white transition-opacity disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {st.state !== "idle" ? "Starting…" : `Approve and import ${preview.tasks} fixes`}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}