import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { copy } from "./copy";

type TaskNotesConfiguration = {
  enabled: boolean;
  source_key: string | null;
  task_root: string | null;
  dependency_archive_root: string | null;
  dependency_archive_prefix: string | null;
  archive_relative_path: string | null;
  excluded_relative_paths: string[];
  vault_name: string | null;
  source_relative_prefix: string | null;
  installed_version: string | null;
  display_name: string | null;
  mappings: Record<string, unknown>;
};

type TaskNotesStatus = {
  integration_id: string;
  revision: number;
  preset_version: string;
  configuration: TaskNotesConfiguration;
  readiness:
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
  last_attempt_at: string | null;
  last_success_at: string | null;
  stale: boolean;
  error_code: string | null;
};

type TaskNotesCollection = {
  runtime: "host" | "docker";
  availability: TaskNotesStatus["availability"];
  sources: TaskNotesStatus[];
};

type TaskNotesDefaults = {
  preset_version: string;
  timezone: string;
  mappings: Record<string, unknown>;
};

type TaskNotesDraft = {
  enabled: boolean;
  displayName: string;
  taskRoot: string;
  archiveRoot: string;
  archivePrefix: string;
  archiveRelativePath: string;
  excludedPaths: string;
  vaultName: string;
  sourcePrefix: string;
  sourcePrefixKnown: boolean;
  installedVersion: string;
  mappings: string;
};

const readinessValues = [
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
const availabilityValues = ["not_configured", "disabled", "pending", "ready", "partial", "unavailable"] as const;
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

function parseConfiguration(value: unknown): TaskNotesConfiguration {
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
    || !(row.display_name === null || typeof row.display_name === "string")
    || !object(row.mappings)
  ) throw new Error("invalid_tasknotes_configuration");
  return {
    enabled: row.enabled,
    source_key: row.source_key,
    task_root: row.task_root,
    dependency_archive_root: row.dependency_archive_root,
    dependency_archive_prefix: row.dependency_archive_prefix,
    archive_relative_path: row.archive_relative_path,
    excluded_relative_paths: row.excluded_relative_paths,
    vault_name: row.vault_name,
    source_relative_prefix: row.source_relative_prefix,
    installed_version: row.installed_version,
    display_name: row.display_name,
    mappings: row.mappings as Record<string, unknown>,
  };
}

function parseStatus(value: unknown): TaskNotesStatus {
  const row = object(value);
  if (
    !row
    || typeof row.integration_id !== "string"
    || !Number.isInteger(row.revision)
    || typeof row.preset_version !== "string"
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
    integration_id: row.integration_id,
    revision: row.revision as number,
    preset_version: row.preset_version,
    configuration: parseConfiguration(row.configuration),
    readiness: row.readiness as TaskNotesStatus["readiness"],
    availability: row.availability as TaskNotesStatus["availability"],
    runtime: row.runtime,
    mount_status: row.mount_status as TaskNotesStatus["mount_status"],
    last_attempt_at: nullableString(row.last_attempt_at),
    last_success_at: nullableString(row.last_success_at),
    stale: row.stale,
    error_code: nullableString(row.error_code),
  };
}

function parseCollection(value: unknown): { collection: TaskNotesCollection; csrfToken: string } {
  const row = object(value);
  if (
    !row
    || typeof row.csrf_token !== "string"
    || !/^[A-Za-z0-9_-]{43}$/.test(row.csrf_token)
    || typeof row.runtime !== "string"
    || (row.runtime !== "host" && row.runtime !== "docker")
    || typeof row.availability !== "string"
    || !availabilityValues.includes(row.availability as (typeof availabilityValues)[number])
    || !Array.isArray(row.sources)
  ) throw new Error("invalid_tasknotes_status");
  return {
    csrfToken: row.csrf_token,
    collection: {
      runtime: row.runtime,
      availability: row.availability as TaskNotesCollection["availability"],
      sources: row.sources.map(parseStatus),
    },
  };
}

function parseDefaults(value: unknown): TaskNotesDefaults {
  const row = object(value);
  const mappings = row ? object(row.mappings) : null;
  if (
    !row
    || typeof row.preset_version !== "string"
    || typeof row.timezone !== "string"
    || !mappings
  ) throw new Error("invalid_tasknotes_defaults");
  return {
    preset_version: row.preset_version,
    timezone: row.timezone,
    mappings,
  };
}

function emptyDraft(defaults: TaskNotesDefaults): TaskNotesDraft {
  return {
    enabled: true,
    displayName: "",
    taskRoot: "",
    archiveRoot: "",
    archivePrefix: "",
    archiveRelativePath: "",
    excludedPaths: "",
    vaultName: "",
    sourcePrefix: "",
    sourcePrefixKnown: false,
    installedVersion: "",
    mappings: JSON.stringify(defaults.mappings, null, 2),
  };
}

function draftFromStatus(status: TaskNotesStatus): TaskNotesDraft {
  const configuration = status.configuration;
  return {
    enabled: configuration.enabled,
    displayName: configuration.display_name ?? "",
    taskRoot: configuration.task_root ?? "",
    archiveRoot: configuration.dependency_archive_root ?? "",
    archivePrefix: configuration.dependency_archive_prefix ?? "",
    archiveRelativePath: configuration.archive_relative_path ?? "",
    excludedPaths: configuration.excluded_relative_paths.join("\n"),
    vaultName: configuration.vault_name ?? "",
    sourcePrefix: configuration.source_relative_prefix ?? "",
    sourcePrefixKnown: configuration.source_relative_prefix !== null,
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

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, "'\\''")}'`;
}

function errorMessage(code: string, errors: Record<string, string>, fallback: string): string {
  return errors[code] ?? `${fallback} (${/^[a-z][a-z0-9_-]{0,63}$/.test(code) ? code : "unknown"})`;
}

function changedMappingFields(
  mappings: Record<string, unknown>,
  defaults: Record<string, unknown>,
): Record<string, unknown> {
  const overrides: Record<string, unknown> = {};
  for (const key of new Set([...Object.keys(defaults), ...Object.keys(mappings)])) {
    const value = Object.prototype.hasOwnProperty.call(mappings, key)
      ? mappings[key]
      : null;
    if (JSON.stringify(value) !== JSON.stringify(defaults[key])) {
      overrides[key] = value;
    }
  }
  return overrides;
}

export function TaskNotesSettings() {
  const [collection, setCollection] = useState<TaskNotesCollection | null>(null);
  const collectionRef = useRef<TaskNotesCollection | null>(null);
  const [defaults, setDefaults] = useState<TaskNotesDefaults | null>(null);
  const [draft, setDraft] = useState<TaskNotesDraft | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [csrfToken, setCsrfToken] = useState("");
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [resetMappings, setResetMappings] = useState(false);
  const dirtyRef = useRef(false);
  const creatingRef = useRef(false);
  const editingIdRef = useRef<string | null>(null);
  const requestLock = useRef(false);
  const controllerRef = useRef<AbortController | null>(null);
  const activeRef = useRef(false);
  const savingRef = useRef(false);
  const requestRevisionRef = useRef(0);
  const refreshPendingRef = useRef(false);

  const loadStatus = useCallback(async () => {
    if (requestLock.current || savingRef.current) {
      if (requestLock.current) refreshPendingRef.current = true;
      return;
    }
    requestLock.current = true;
    setLoading(collectionRef.current === null);
    refreshPendingRef.current = false;
    const requestRevision = requestRevisionRef.current;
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
      if (!response.ok) throw new Error(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
      const next = parseCollection(body);
      if (
        !activeRef.current
        || controller.signal.aborted
        || requestRevision !== requestRevisionRef.current
      ) return;
      collectionRef.current = next.collection;
      setCollection(next.collection);
      setCsrfToken(next.csrfToken);
      setLoadError(false);
      if (!dirtyRef.current && !creatingRef.current && editingIdRef.current !== null) {
        const current = next.collection.sources.find((source) => source.integration_id === editingIdRef.current);
        if (current) setDraft(draftFromStatus(current));
      }
    } catch {
      if (activeRef.current && !controller.signal.aborted) setLoadError(true);
    } finally {
      window.clearTimeout(timeout);
      requestLock.current = false;
      if (controllerRef.current === controller) controllerRef.current = null;
      if (activeRef.current) setLoading(false);
      if (activeRef.current && refreshPendingRef.current && !savingRef.current) {
        refreshPendingRef.current = false;
        window.setTimeout(() => void loadStatus(), 0);
      }
    }
  }, []);

  const loadDefaults = useCallback(async () => {
    try {
      const response = await fetch("/api/integrations/tasknotes/defaults", {
        headers: { "X-CoS-Request": "integrations" },
        cache: "no-store",
      });
      const body: unknown = await response.json();
      const row = object(body);
      if (!response.ok) throw new Error(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
      if (activeRef.current) setDefaults(parseDefaults(body));
    } catch {
      if (activeRef.current) setErrorCode("tasknotes_configuration_unavailable");
    }
  }, []);

  useEffect(() => {
    activeRef.current = true;
    void loadDefaults();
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
  }, [loadDefaults, loadStatus]);

  const setEditorState = (id: string | null, create: boolean) => {
    editingIdRef.current = id;
    creatingRef.current = create;
    setEditingId(id);
    setCreating(create);
    dirtyRef.current = false;
    setDirty(false);
    setResetMappings(false);
    setErrorCode(null);
    setSaved(false);
  };

  const beginCreate = () => {
    if (!defaults) return;
    setEditorState(null, true);
    setDraft(emptyDraft(defaults));
  };

  const beginEdit = (status: TaskNotesStatus) => {
    setEditorState(status.integration_id, false);
    setDraft(draftFromStatus(status));
  };


  const update = (field: keyof TaskNotesDraft, value: string | boolean) => {
    setDraft((previous) => previous ? { ...previous, [field]: value } : previous);
    dirtyRef.current = true;
    setDirty(true);
    setSaved(false);
    setErrorCode(null);
    if (field === "mappings") {
      setResetMappings(false);
    }
  };

  const applyStatus = (next: TaskNotesStatus) => {
    const previous = collectionRef.current;
    if (!previous) return;
    const updated = {
      ...previous,
      sources: previous.sources.map((source) =>
        source.integration_id === next.integration_id ? next : source
      ),
    };
    collectionRef.current = updated;
    setCollection(updated);
  };

  const mutateSource = async (integrationId: string, payload: Record<string, unknown>) => {
    requestRevisionRef.current += 1;
    refreshPendingRef.current = true;
    controllerRef.current?.abort();
    if (!csrfToken) throw new Error("csrf_rejected");
    const response = await fetch(`/api/integrations/tasknotes/${encodeURIComponent(integrationId)}`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-CoS-Request": "integrations",
        "X-CSRF-Token": csrfToken,
      },
      cache: "no-store",
      body: JSON.stringify(payload),
    });
    const body: unknown = await response.json();
    const row = object(body);
    if (!response.ok) throw new Error(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
    if (typeof row?.csrf_token === "string") setCsrfToken(row.csrf_token);
    const next = parseStatus(body);
    applyStatus(next);
    return next;
  };

  const toggleSource = async (status: TaskNotesStatus, enabled: boolean) => {
    if (savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setErrorCode(null);
    try {
      await mutateSource(status.integration_id, { revision: status.revision, enabled });
    } catch (error) {
      setErrorCode(error instanceof Error ? error.message : "tasknotes_configuration_unavailable");
    } finally {
      savingRef.current = false;
    }
    await loadStatus();
    setSaving(false);
  };

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft || !csrfToken) {
      setErrorCode("csrf_rejected");
      return;
    }
    let mappings: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(draft.mappings);
      const mappingObject = object(parsed);
      if (!mappingObject) throw new Error("invalid_mappings");
      mappings = mappingObject;
    } catch {
      setErrorCode("invalid_mappings");
      return;
    }
    savingRef.current = true;
    requestRevisionRef.current += 1;
    setSaving(true);
    controllerRef.current?.abort();
    setErrorCode(null);
    const optional = (value: string) => value.trim() || null;
    const configuration = {
      task_root: draft.taskRoot.trim(),
      dependency_archive_root: optional(draft.archiveRoot),
      dependency_archive_prefix: optional(draft.archivePrefix),
      archive_relative_path: optional(draft.archiveRelativePath),
      excluded_relative_paths: draft.excludedPaths.split("\n").map((path) => path.trim()).filter(Boolean),
      display_name: optional(draft.displayName),
      vault_name: optional(draft.vaultName),
      source_relative_prefix: draft.sourcePrefixKnown ? draft.sourcePrefix.trim() : null,
      installed_version: optional(draft.installedVersion),
    };
    let refreshAfterSave = false;
    try {
      if (creating) {
        if (!defaults) throw new Error("tasknotes_configuration_unavailable");
        const mappingOverrides = changedMappingFields(mappings, defaults.mappings);
        const payload: Record<string, unknown> = { ...configuration, mapping_overrides: mappingOverrides };
        const response = await fetch("/api/integrations/tasknotes", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CoS-Request": "integrations",
            "X-CSRF-Token": csrfToken,
          },
          cache: "no-store",
          body: JSON.stringify(payload),
        });
        const body: unknown = await response.json();
        const row = object(body);
        if (!response.ok) throw new Error(typeof row?.error === "string" ? row.error : "tasknotes_configuration_unavailable");
        if (typeof row?.csrf_token === "string") setCsrfToken(row.csrf_token);
        const next = parseStatus(body);
        const previous = collectionRef.current;
        if (previous) {
          const updated = { ...previous, sources: [...previous.sources, next] };
          collectionRef.current = updated;
          setCollection(updated);
        }
      } else {
        const current = collection?.sources.find((source) => source.integration_id === editingId);
        if (!current) throw new Error("tasknotes_source_not_found");
        const payload: Record<string, unknown> = {
          revision: current.revision,
          enabled: draft.enabled,
          ...configuration,
        };
        if (resetMappings) payload.reset_mappings = true;
        else payload.mappings = mappings;
        await mutateSource(current.integration_id, payload);
      }
      dirtyRef.current = false;
      setDirty(false);
      setSaved(true);
      setEditorState(null, false);
      setDraft(null);
      refreshAfterSave = true;
    } catch (error) {
      setErrorCode(error instanceof Error ? error.message : "tasknotes_configuration_unavailable");
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
    if (refreshAfterSave) await loadStatus();
  }

  const resetToDefaults = () => {
    if (!defaults || !window.confirm(tasknotesCopy.resetWarning)) return;
    setDraft((previous) => previous ? { ...previous, mappings: JSON.stringify(defaults.mappings, null, 2) } : previous);
    setResetMappings(true);
    dirtyRef.current = true;
    setDirty(true);
    setSaved(false);
    setErrorCode(null);
  };

  const tasknotesCopy = copy.integrations.tasknotes;
  const errors = tasknotesCopy.errors as Record<string, string>;
  const statusMessages = tasknotesCopy.statuses as Record<string, string>;
  const shellCommand = (status: TaskNotesStatus) => {
    const taskPath = status.configuration.task_root ?? "";
    const archive = status.configuration.dependency_archive_root;
    return `./scripts/tasknotes-source add ${shellQuote(taskPath)}${archive ? ` --archive ${shellQuote(archive)}` : ""}`;
  };

  return (
    <section className="integration-card card tasknotes-settings" aria-labelledby="tasknotes-heading">
      <div className="integration-card-heading">
        <div>
          <h2 id="tasknotes-heading">{tasknotesCopy.title}</h2>
          <p>{tasknotesCopy.description}</p>
        </div>
        <span className={`integration-status ${collection?.availability === "ready" ? "good" : "warn"}`} role="status">
          {collection ? copy.availability[collection.availability] : loading ? copy.integrations.loading : statusMessages.unavailable}
        </span>
      </div>
      {loadError && <p className="integration-alert error" role="alert">{tasknotesCopy.loadError}</p>}
      {errorCode && (
        <p className="integration-alert error" role="alert">
          {errorMessage(errorCode, errors, tasknotesCopy.unknownError)}
        </p>
      )}
      {saved && <p className="integration-alert" role="status">{tasknotesCopy.saved}</p>}

      <div className="tasknotes-source-list">
        {collection?.sources.map((status) => {
          const name = status.configuration.display_name?.trim() || `${tasknotesCopy.sourceFallback} ${status.integration_id.slice(-8)}`;
          const accessRequired = status.runtime === "docker"
            && [
              "task_root_mount_required",
              "task_root_mount_mismatch",
              "task_root_mount_unavailable",
              "dependency_archive_mount_required",
              "dependency_archive_mount_mismatch",
              "dependency_archive_mount_unavailable",
            ].includes(status.error_code ?? "");
          return (
            <article className="tasknotes-source-card" key={status.integration_id}>
              <div className="tasknotes-source-heading">
                <div>
                  <h3>{name}</h3>
                  <p className="tasknotes-path">{status.configuration.task_root}</p>
                </div>
                <span className={`integration-status ${status.availability === "ready" ? "good" : "warn"}`} role="status">
                  {statusMessages[status.readiness] ?? statusMessages.unavailable}
                </span>
              </div>
              <dl className="tasknotes-status-grid">
                <dt>{tasknotesCopy.freshness}</dt>
                <dd>{shownTimestamp(status.last_success_at)}{status.stale ? ` · ${copy.availability.stale}` : ""}</dd>
                <dt>{tasknotesCopy.attempt}</dt>
                <dd>{shownTimestamp(status.last_attempt_at)}</dd>
                <dt>{tasknotesCopy.preset}</dt>
                <dd>{status.preset_version}</dd>
                {status.runtime === "docker" && (
                  <>
                    <dt>{tasknotesCopy.mount}</dt>
                    <dd>{tasknotesCopy.mountStatuses[status.mount_status]}</dd>
                  </>
                )}
              </dl>
              {status.error_code && (
                <p className="integration-alert warning" role="status">
                  {errorMessage(status.error_code, errors, tasknotesCopy.unknownError)}
                </p>
              )}
              {accessRequired && (
                <aside className="integration-host-help">
                  <p>{tasknotesCopy.accessHelp}</p>
                  <code>{shellCommand(status)}</code>
                </aside>
              )}
              <div className="tasknotes-source-actions">
                <label className="tasknotes-toggle">
                  <input
                    type="checkbox"
                    checked={status.configuration.enabled}
                    onChange={(event) => void toggleSource(status, event.target.checked)}
                    disabled={saving}
                  />
                  <span>{tasknotesCopy.enabled}</span>
                </label>
                <button className="integration-button" type="button" onClick={() => beginEdit(status)} disabled={saving}>
                  {tasknotesCopy.edit}
                </button>
              </div>
            </article>
          );
        })}
      </div>
      {collection?.sources.length === 0 && <p className="tasknotes-empty">{tasknotesCopy.noSources}</p>}
      <div className="tasknotes-add-action">
        <button className="integration-button primary" type="button" onClick={beginCreate} disabled={!defaults || saving}>
          {tasknotesCopy.add}
        </button>
      </div>

      {draft && (
        <form className="tasknotes-form" onSubmit={(event) => void save(event)}>
          <div className="integration-card-heading tasknotes-editor-heading">
            <div>
              <h3>{creating ? tasknotesCopy.addTitle : tasknotesCopy.editTitle}</h3>
              <p>{tasknotesCopy.pathFirstHelp}</p>
            </div>
            <button className="integration-button" type="button" onClick={() => { setEditorState(null, false); setDraft(null); }} disabled={saving}>
              {tasknotesCopy.cancel}
            </button>
          </div>
          <div className="tasknotes-fields">
            <label className="tasknotes-path-first">
              <span>{tasknotesCopy.taskRoot}</span>
              <input
                value={draft.taskRoot}
                onChange={(event) => update("taskRoot", event.target.value)}
                autoComplete="off"
                spellCheck={false}
                required
                aria-required="true"
              />
            </label>
            <label>
              <span>{tasknotesCopy.dependencyArchiveRoot}</span>
              <input
                value={draft.archiveRoot}
                onChange={(event) => update("archiveRoot", event.target.value)}
                autoComplete="off"
                spellCheck={false}
              />
              <small>{tasknotesCopy.dependencyArchiveRootHelp}</small>
            </label>
            <label>
              <span>{tasknotesCopy.displayName}</span>
              <input value={draft.displayName} onChange={(event) => update("displayName", event.target.value)} autoComplete="off" />
            </label>
          </div>
          <details className="tasknotes-advanced">
            <summary>{tasknotesCopy.advanced}</summary>
            <p>{tasknotesCopy.presetNote} <strong>{defaults?.preset_version ?? "tasknotes-v1"}</strong></p>
            <div className="tasknotes-fields">
              <label>
                <span>{tasknotesCopy.archiveRelativePath}</span>
                <input value={draft.archiveRelativePath} onChange={(event) => update("archiveRelativePath", event.target.value)} autoComplete="off" spellCheck={false} />
              </label>
              <label>
                <span>{tasknotesCopy.dependencyArchivePrefix}</span>
                <input value={draft.archivePrefix} onChange={(event) => update("archivePrefix", event.target.value)} autoComplete="off" spellCheck={false} />
                <small>{tasknotesCopy.archivePrefixHelp}</small>
              </label>
              <label>
                <span>{tasknotesCopy.excluded}</span>
                <textarea rows={3} value={draft.excludedPaths} onChange={(event) => update("excludedPaths", event.target.value)} spellCheck={false} />
              </label>
              <label>
                <span>{tasknotesCopy.vault}</span>
                <input value={draft.vaultName} onChange={(event) => update("vaultName", event.target.value)} autoComplete="off" />
              </label>
              <label>
                <span>{tasknotesCopy.prefix}</span>
                <input
                  value={draft.sourcePrefix}
                  onChange={(event) => {
                    update("sourcePrefix", event.target.value);
                    if (event.target.value !== "") update("sourcePrefixKnown", true);
                  }}
                  autoComplete="off"
                  spellCheck={false}
                  disabled={!draft.sourcePrefixKnown}
                />
                <small>{tasknotesCopy.prefixHelp}</small>
              </label>
              <label className="tasknotes-inline-toggle">
                <input
                  type="checkbox"
                  checked={draft.sourcePrefixKnown}
                  onChange={(event) => update("sourcePrefixKnown", event.target.checked)}
                />
                <span>{tasknotesCopy.prefixKnown}</span>
              </label>
              <label>
                <span>{tasknotesCopy.version}</span>
                <input value={draft.installedVersion} onChange={(event) => update("installedVersion", event.target.value)} autoComplete="off" />
              </label>
              <label className="tasknotes-mappings">
                <span>{tasknotesCopy.mappings}</span>
                <textarea
                  rows={18}
                  value={draft.mappings}
                  onChange={(event) => update("mappings", event.target.value)}
                  spellCheck={false}
                  autoCapitalize="off"
                  autoComplete="off"
                />
                <small>{tasknotesCopy.mappingsHelp} {tasknotesCopy.timezoneHelp}</small>
              </label>
            </div>
            <button className="integration-button" type="button" onClick={resetToDefaults} disabled={saving || !defaults}>
              {tasknotesCopy.resetMappings}
            </button>
          </details>
          {!creating && <label className="tasknotes-toggle tasknotes-editor-toggle">
            <input type="checkbox" checked={draft.enabled} onChange={(event) => update("enabled", event.target.checked)} />
            <span>{tasknotesCopy.enabled}</span>
          </label>}
          <div className="integration-actions">
            <button className="integration-button primary" type="submit" disabled={saving} aria-busy={saving}>
              {saving ? tasknotesCopy.saving : tasknotesCopy.save}
            </button>
            {dirty && <span className="tasknotes-unsaved" role="status">{tasknotesCopy.unsavedChanges}</span>}
          </div>
        </form>
      )}
    </section>
  );
}
