import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { copy } from "./copy";

type TaskNotesConfiguration = {
  enabled: boolean;
  source_key: string | null;
  task_root: string | null;
  archive_relative_path: string | null;
  dependency_archive_root: string | null;
  dependency_archive_prefix: string | null;
  excluded_relative_paths: string[];
  vault_name: string | null;
  source_relative_prefix: string | null;
  installed_version: string | null;
  mappings: Record<string, unknown>;
};

type TaskNotesStatus = {
  configuration: TaskNotesConfiguration | null;
  readiness:
    | "not_configured"
    | "disabled"
    | "mount_required"
    | "mount_mismatch"
    | "task_root_unavailable"
    | "dependency_archive_unavailable"
    | "configuration_incomplete"
    | "ready"
    | "pending"
    | "partial"
    | "unavailable";
  availability: "not_configured" | "disabled" | "pending" | "ready" | "partial" | "unavailable";
  runtime: "host" | "docker";
  mount_status: "not_applicable" | "required" | "mismatch" | "mounted" | "unavailable";
  mounted_host_path: string | null;
  last_attempt_at: string | null;
  last_success_at: string | null;
  stale: boolean;
  error_code: string | null;
};

type TaskNotesForm = {
  enabled: boolean;
  sourceKey: string;
  taskRoot: string;
  archivePath: string;
  excludedPaths: string;
  vaultName: string;
  dependencyArchiveRoot: string;
  dependencyArchivePrefix: string;
  sourcePrefix: string;
  installedVersion: string;
  mappings: string;
};

const emptyForm: TaskNotesForm = {
  enabled: false,
  sourceKey: "",
  taskRoot: "",
  archivePath: "",
  dependencyArchiveRoot: "",
  dependencyArchivePrefix: "",
  excludedPaths: "",
  vaultName: "",
  sourcePrefix: "",
  installedVersion: "",
  mappings: "{}",
};

const readinessValues = [
  "not_configured",
  "disabled",
  "mount_required",
  "mount_mismatch",
  "task_root_unavailable",
  "dependency_archive_unavailable",
  "configuration_incomplete",
  "ready",
  "pending",
  "partial",
  "unavailable",
] as const;
const availabilityValues = [
  "not_configured",
  "disabled",
  "pending",
  "ready",
  "partial",
  "unavailable",
] as const;
const mountValues = ["not_applicable", "required", "mismatch", "mounted", "unavailable"] as const;

function object(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function nullableString(value: unknown): string | null {
  if (value !== null && typeof value !== "string") throw new Error("invalid_tasknotes_status");
  return value;
}

function tasknotesErrorMessage(
  code: string,
  errors: Record<string, string>,
  fallback: string,
): string {
  const known = errors[code];
  if (known) return known;
  const safeCode = /^[a-z][a-z0-9_-]{0,63}$/.test(code) ? code : "unknown";
  return `${fallback} (${safeCode})`;
}

function parseConfiguration(value: unknown): TaskNotesConfiguration | null {
  if (value === null) return null;
  const row = object(value);
  if (
    !row
    || typeof row.enabled !== "boolean"
    || !(row.source_key === null || typeof row.source_key === "string")
    || !(row.task_root === null || typeof row.task_root === "string")
    || !(row.dependency_archive_root === null || typeof row.dependency_archive_root === "string")
    || !(row.dependency_archive_prefix === null || typeof row.dependency_archive_prefix === "string")
    || !(row.archive_relative_path === null || typeof row.archive_relative_path === "string")
    || !Array.isArray(row.excluded_relative_paths)
    || !row.excluded_relative_paths.every((path) => typeof path === "string")
    || !(row.vault_name === null || typeof row.vault_name === "string")
    || !(row.source_relative_prefix === null || typeof row.source_relative_prefix === "string")
    || !(row.installed_version === null || typeof row.installed_version === "string")
    || !object(row.mappings)
  ) throw new Error("invalid_tasknotes_configuration");
  return {
    enabled: row.enabled,
    source_key: row.source_key,
    task_root: row.task_root,
    archive_relative_path: row.archive_relative_path,
    dependency_archive_root: row.dependency_archive_root,
    dependency_archive_prefix: row.dependency_archive_prefix,
    excluded_relative_paths: row.excluded_relative_paths,
    vault_name: row.vault_name,
    source_relative_prefix: row.source_relative_prefix,
    installed_version: row.installed_version,
    mappings: row.mappings as Record<string, unknown>,
  };
}

function parseStatus(value: unknown): TaskNotesStatus {
  const row = object(value);
  if (
    !row
    || typeof row.readiness !== "string"
    || !readinessValues.includes(row.readiness as (typeof readinessValues)[number])
    || typeof row.availability !== "string"
    || !availabilityValues.includes(row.availability as (typeof availabilityValues)[number])
    || (row.runtime !== "host" && row.runtime !== "docker")
    || typeof row.mount_status !== "string"
    || !mountValues.includes(row.mount_status as (typeof mountValues)[number])
    || typeof row.stale !== "boolean"
  ) throw new Error("invalid_tasknotes_status");
  return {
    configuration: parseConfiguration(row.configuration),
    readiness: row.readiness as TaskNotesStatus["readiness"],
    availability: row.availability as TaskNotesStatus["availability"],
    runtime: row.runtime,
    mount_status: row.mount_status as TaskNotesStatus["mount_status"],
    mounted_host_path: nullableString(row.mounted_host_path),
    last_attempt_at: nullableString(row.last_attempt_at),
    last_success_at: nullableString(row.last_success_at),
    stale: row.stale,
    error_code: nullableString(row.error_code),
  };
}

function formFromConfiguration(configuration: TaskNotesConfiguration | null): TaskNotesForm {
  if (configuration === null) return { ...emptyForm };
  return {
    enabled: configuration.enabled,
    sourceKey: configuration.source_key ?? "",
    taskRoot: configuration.task_root ?? "",
    archivePath: configuration.archive_relative_path ?? "",
    dependencyArchiveRoot: configuration.dependency_archive_root ?? "",
    dependencyArchivePrefix: configuration.dependency_archive_prefix ?? "",
    excludedPaths: configuration.excluded_relative_paths.join("\n"),
    vaultName: configuration.vault_name ?? "",
    sourcePrefix: configuration.source_relative_prefix ?? "",
    installedVersion: configuration.installed_version ?? "",
    mappings: JSON.stringify(configuration.mappings, null, 2),
  };
}

function shownTimestamp(value: string | null): string {
  if (value === null) return "—";
  const parsed = new Date(value);
  return Number.isFinite(parsed.getTime())
    ? new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium", timeStyle: "short" }).format(parsed)
    : value;
}

export function TaskNotesSettings() {
  const [status, setStatus] = useState<TaskNotesStatus | null>(null);
  const [form, setForm] = useState<TaskNotesForm>(emptyForm);
  const [csrfToken, setCsrfToken] = useState("");
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const dirtyRef = useRef(false);
  const requestLock = useRef(false);
  const controllerRef = useRef<AbortController | null>(null);
  const statusRef = useRef<TaskNotesStatus | null>(null);
  const activeRef = useRef(false);
  const savingRef = useRef(false);
  const requestRevisionRef = useRef(0);

  const loadStatus = useCallback(async () => {
    if (requestLock.current || savingRef.current) return;
    requestLock.current = true;
    const requestRevision = requestRevisionRef.current;
    setLoading(statusRef.current === null);
    const controller = new AbortController();
    controllerRef.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 5_000);
    try {
      const response = await fetch("/api/integrations/tasknotes", {
        headers: { "X-CoS-Request": "integrations" },
        cache: "no-store",
        signal: controller.signal,
      });
      const body: unknown = await response.json();
      const row = object(body);
      if (!response.ok) {
        throw new Error(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
      }
      if (typeof row?.csrf_token !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(row.csrf_token)) {
        throw new Error("invalid_tasknotes_status");
      }
      if (requestRevision !== requestRevisionRef.current || controller.signal.aborted) return;
      const nextStatus = parseStatus(body);
      statusRef.current = nextStatus;
      setStatus(nextStatus);
      setCsrfToken(row.csrf_token);
      setLoadError(false);
      if (!dirtyRef.current) setForm(formFromConfiguration(nextStatus.configuration));
    } catch {
      if (
        activeRef.current
        && requestRevision === requestRevisionRef.current
        && !controller.signal.aborted
      ) setLoadError(true);
    } finally {
      window.clearTimeout(timeout);
      requestLock.current = false;
      if (controllerRef.current === controller) controllerRef.current = null;
      if (activeRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    activeRef.current = true;
    void loadStatus();
    const interval = window.setInterval(() => void loadStatus(), 30_000);
    const refreshOnReturn = () => {
      if (document.visibilityState === "visible") void loadStatus();
    };
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", refreshOnReturn);
      activeRef.current = false;
      controllerRef.current?.abort();
    };
  }, [loadStatus]);

  const update = (field: keyof TaskNotesForm, value: string | boolean) => {
    setForm((previous) => ({ ...previous, [field]: value }));
    dirtyRef.current = true;
    setDirty(true);
    setSaved(false);
    setErrorCode(null);
  };

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!csrfToken) {
      setErrorCode("csrf_rejected");
      return;
    }
    let mappings: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(form.mappings);
      const mappingObject = object(parsed);
      if (!mappingObject) throw new Error("invalid_mappings");
      mappings = mappingObject;
    } catch {
      setErrorCode("invalid_mappings");
      return;
    }

    savingRef.current = true;
    requestRevisionRef.current += 1;
    controllerRef.current?.abort();
    setSaving(true);
    const configuration = {
      enabled: form.enabled,
      source_key: form.sourceKey.trim() || null,
      task_root: form.taskRoot.trim() || null,
      archive_relative_path: form.archivePath.trim() || null,
      dependency_archive_root: form.dependencyArchiveRoot.trim() || null,
      dependency_archive_prefix: form.dependencyArchivePrefix.trim() || null,
      excluded_relative_paths: form.excludedPaths
        .split("\n")
        .map((path) => path.trim())
        .filter(Boolean),
      vault_name: form.vaultName.trim() || null,
      source_relative_prefix: form.vaultName.trim() ? form.sourcePrefix.trim() : null,
      installed_version: form.installedVersion.trim() || null,
      mappings,
    };
    try {
      const response = await fetch("/api/integrations/tasknotes", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-CoS-Request": "integrations",
          "X-CSRF-Token": csrfToken,
        },
        cache: "no-store",
        body: JSON.stringify(configuration),
      });
      const body: unknown = await response.json();
      const row = object(body);
      if (!response.ok) {
        setErrorCode(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
        return;
      }
      const nextStatus = parseStatus(body);
      statusRef.current = nextStatus;
      setStatus(nextStatus);
      setForm(formFromConfiguration(nextStatus.configuration));
      dirtyRef.current = false;
      setDirty(false);
      setSaved(true);
    } catch {
      setErrorCode("tasknotes_configuration_unavailable");
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  const tasknotesCopy = copy.integrations.tasknotes;
  const statusLabel = status
    ? tasknotesCopy.statuses[status.readiness] ?? tasknotesCopy.statuses.unavailable
    : loading ? copy.integrations.loading : tasknotesCopy.statuses.unavailable;
  const errors = tasknotesCopy.errors as Record<string, string>;

  return (
    <section className="integration-card card tasknotes-settings" aria-labelledby="tasknotes-heading">
      <div className="integration-card-heading">
        <div>
          <h2 id="tasknotes-heading">{tasknotesCopy.title}</h2>
          <p>{tasknotesCopy.description}</p>
        </div>
        <span className={`integration-status ${status?.availability === "ready" ? "good" : "warn"}`} role="status">
          {statusLabel}
        </span>
      </div>
      {loadError && <p className="integration-alert error" role="alert">{tasknotesCopy.loadError}</p>}
      {status?.error_code && (
        <p className="integration-alert warning" role="status">
          {tasknotesErrorMessage(status.error_code, errors, tasknotesCopy.unknownError)}
        </p>
      )}
      {errorCode && (
        <p className="integration-alert error" role="alert">
          {tasknotesErrorMessage(errorCode, errors, tasknotesCopy.unknownError)}
        </p>
      )}
      {saved && <p className="integration-alert" role="status">{tasknotesCopy.saved}</p>}
      {status && (
        <div className="tasknotes-status-grid" aria-label={tasknotesCopy.title}>
          <span>{tasknotesCopy.runtime}</span>
          <strong>{status.runtime === "docker" ? "Docker" : tasknotesCopy.runtimeHost}</strong>
          <span>{tasknotesCopy.attempt}</span>
          <strong>{shownTimestamp(status.last_attempt_at)}</strong>
          <span>{tasknotesCopy.freshness}</span>
          <strong>{shownTimestamp(status.last_success_at)}{status.stale ? ` · ${copy.availability.stale}` : ""}</strong>
          {status.runtime === "docker" && (
            <>
              <span>{tasknotesCopy.configuredPath}</span>
              <strong className="tasknotes-path">{status.configuration?.task_root ?? "—"}</strong>
              <span>{tasknotesCopy.mountedPath}</span>
              <strong className="tasknotes-path">{status.mounted_host_path ?? "—"}</strong>
              <span>{tasknotesCopy.containerPath}</span>
              <strong>{tasknotesCopy.mountStatuses[status.mount_status]}</strong>
            </>
          )}
        </div>
      )}
      <form className="tasknotes-form" onSubmit={(event) => void save(event)}>
        <label className="tasknotes-toggle">
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(event) => update("enabled", event.target.checked)}
          />
          <span>{tasknotesCopy.enabled}</span>
        </label>
        <div className="tasknotes-fields">
          <label>
            <span>{tasknotesCopy.sourceKey}</span>
            <input value={form.sourceKey} onChange={(event) => update("sourceKey", event.target.value)} autoComplete="off" />
            <small>{tasknotesCopy.sourceKeyHelp}</small>
          </label>
          <label>
            <span>{tasknotesCopy.taskRoot}</span>
            <input value={form.taskRoot} onChange={(event) => update("taskRoot", event.target.value)} autoComplete="off" spellCheck={false} />
          </label>
          <label>
            <span>{tasknotesCopy.archive}</span>
            <input value={form.archivePath} onChange={(event) => update("archivePath", event.target.value)} autoComplete="off" spellCheck={false} />
          </label>
          <label>
            <span>{tasknotesCopy.dependencyArchiveRoot}</span>
            <input value={form.dependencyArchiveRoot} onChange={(event) => update("dependencyArchiveRoot", event.target.value)} autoComplete="off" spellCheck={false} />
            <small>{tasknotesCopy.dependencyArchiveRootHelp}</small>
          </label>
          <label>
            <span>{tasknotesCopy.excluded}</span>
            <textarea rows={3} value={form.excludedPaths} onChange={(event) => update("excludedPaths", event.target.value)} spellCheck={false} />
          </label>
          <label>
            <span>{tasknotesCopy.vault}</span>
            <input value={form.vaultName} onChange={(event) => update("vaultName", event.target.value)} autoComplete="off" />
          </label>
          <label>
            <span>{tasknotesCopy.prefix}</span>
            <input value={form.sourcePrefix} onChange={(event) => update("sourcePrefix", event.target.value)} autoComplete="off" spellCheck={false} />
            <small>{tasknotesCopy.prefixHelp}</small>
          </label>
          <label>
            <span>{tasknotesCopy.dependencyArchivePrefix}</span>
            <input value={form.dependencyArchivePrefix} onChange={(event) => update("dependencyArchivePrefix", event.target.value)} autoComplete="off" spellCheck={false} />
            <small>{tasknotesCopy.dependencyArchivePrefixHelp}</small>
          </label>
          <label>
            <span>{tasknotesCopy.version}</span>
            <input value={form.installedVersion} onChange={(event) => update("installedVersion", event.target.value)} autoComplete="off" />
          </label>
          <label className="tasknotes-mappings">
            <span>{tasknotesCopy.mappings}</span>
            <textarea
              rows={16}
              value={form.mappings}
              onChange={(event) => update("mappings", event.target.value)}
              spellCheck={false}
              autoCapitalize="off"
              autoComplete="off"
            />
            <small>{tasknotesCopy.mappingsHelp}</small>
          </label>
          <details className="tasknotes-mapping-help">
            <summary>{tasknotesCopy.mappingExampleTitle}</summary>
            <pre><code>{tasknotesCopy.mappingExample}</code></pre>
            <p>{tasknotesCopy.mappingExampleHelp}</p>
            <ul className="tasknotes-mapping-fields">
              {tasknotesCopy.mappingFields.map((field) => <li key={field}>{field}</li>)}
            </ul>
          </details>
        </div>
        {status?.runtime === "docker" && (
          <aside className="integration-host-help">
            <p>{tasknotesCopy.help}</p>
            <code>
              {form.dependencyArchiveRoot.trim()
                ? tasknotesCopy.archiveComposeCommand
                : tasknotesCopy.composeCommand}
            </code>
          </aside>
        )}
        <div className="integration-actions">
          <button className="integration-button primary" type="submit" disabled={saving} aria-busy={saving}>
            {saving ? tasknotesCopy.saving : tasknotesCopy.save}
          </button>
          <button className="integration-button" type="button" onClick={() => void loadStatus()} disabled={loading}>
            {tasknotesCopy.refresh}
          </button>
          {dirty && <span className="tasknotes-unsaved" role="status">{tasknotesCopy.unsavedChanges}</span>}
        </div>
      </form>
    </section>
  );
}
