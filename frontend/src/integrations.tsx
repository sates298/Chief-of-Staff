import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { copy } from "./copy";
import { RemindersCard } from "./reminders";

type Account = {
  id: string;
  displayName: string;
  authorizationStatus: string;
  credentialStatus: string;
  capabilities: string[];
  lastErrorCode: string | null;
  revocationUnconfirmed: boolean;
};

type IntegrationStatus = {
  canonicalOrigin: string;
  csrfToken: string;
  vaultStatus: string;
  clientConfigured: boolean;
  accounts: Account[];
};

type PageState =
  | { kind: "loading" }
  | { kind: "error"; code: string; canonicalOrigin?: string }
  | { kind: "ready"; value: IntegrationStatus };

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function safeLoopbackOrigin(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  try {
    const url = new URL(value);
    if (
      (url.protocol !== "http:" && url.protocol !== "https:") ||
      url.hostname !== "127.0.0.1" ||
      url.username !== "" ||
      url.password !== "" ||
      url.pathname !== "/" ||
      url.search !== "" ||
      url.hash !== ""
    ) return undefined;
    return url.origin;
  } catch {
    return undefined;
  }
}

function parseStatus(value: unknown): IntegrationStatus {
  const row = record(value);
  if (
    !row ||
    typeof row.canonical_origin !== "string" ||
    !safeLoopbackOrigin(row.canonical_origin) ||
    typeof row.csrf_token !== "string" ||
    typeof row.vault_status !== "string" ||
    typeof row.client_configured !== "boolean" ||
    !Array.isArray(row.accounts)
  ) throw new Error("invalid_status");

  const accounts = row.accounts.map((entry): Account => {
    const account = record(entry);
    if (
      !account ||
      typeof account.id !== "string" ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(account.id) ||
      typeof account.display_name !== "string" ||
      typeof account.authorization_status !== "string" ||
      typeof account.credential_status !== "string" ||
      !Array.isArray(account.capabilities) ||
      !account.capabilities.every((capability) => typeof capability === "string") ||
      !(account.last_error_code === null || typeof account.last_error_code === "string") ||
      typeof account.revocation_unconfirmed !== "boolean"
    ) throw new Error("invalid_account");
    return {
      id: account.id,
      displayName: account.display_name,
      authorizationStatus: account.authorization_status,
      credentialStatus: account.credential_status,
      capabilities: account.capabilities,
      lastErrorCode: account.last_error_code,
      revocationUnconfirmed: account.revocation_unconfirmed,
    };
  });

  return {
    canonicalOrigin: row.canonical_origin,
    csrfToken: row.csrf_token,
    vaultStatus: row.vault_status,
    clientConfigured: row.client_configured,
    accounts,
  };
}

function safeMessage(messages: Record<string, string>, code: string | null | undefined): string {
  return code ? messages[code] ?? messages.integration_unavailable : messages.integration_unavailable;
}

function AuthorizationForm({
  csrfToken,
  accountId,
  disabled,
  label,
}: {
  csrfToken: string;
  accountId?: string;
  disabled: boolean;
  label: string;
}) {
  return (
    <form method="post" action="/api/integrations/google/authorize">
      <input type="hidden" name="csrf_token" value={csrfToken} />
      {accountId && <input type="hidden" name="account_id" value={accountId} />}
      <button className="integration-button primary" type="submit" disabled={disabled}>
        {label}
      </button>
    </form>
  );
}

const statusMessages = copy.integrations.status as Record<string, string>;
const credentialMessages = copy.integrations.credential as Record<string, string>;
const errorMessages = copy.integrations.errors as Record<string, string>;
const resultMessages = copy.integrations.results as Record<string, string>;

const grantMayRemainResults: Record<string, true> = {
  wrong_account: true,
  identity_token_invalid: true,
  required_scopes_missing: true,
  refresh_token_missing: true,
  credential_store_unavailable: true,
  authorization_persistence_failed: true,
  account_unavailable: true,
  provider_response_invalid: true,
  provider_unavailable: true,
  invalid_grant: true,
  workspace_policy_blocked: true,
  authorization_failed: true,
};
const vaultMessages = copy.integrations.vault as Record<string, string>;

export function IntegrationsView() {
  const [state, setState] = useState<PageState>({ kind: "loading" });
  const [busyAccount, setBusyAccount] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [recentUnconfirmed, setRecentUnconfirmed] = useState<string[]>([]);

  const load = useCallback(async () => {
    setState((previous) => previous.kind === "ready" ? previous : { kind: "loading" });
    try {
      const response = await fetch("/api/integrations", {
        headers: { "X-CoS-Request": "integrations" },
        cache: "no-store",
      });
      const body: unknown = await response.json();
      const row = record(body);
      if (!response.ok) {
        setState({
          kind: "error",
          code: typeof row?.error === "string" ? row.error : "integration_unavailable",
          canonicalOrigin: safeLoopbackOrigin(row?.canonical_origin),
        });
        return;
      }
      setState({ kind: "ready", value: parseStatus(body) });
    } catch {
      setState({ kind: "error", code: "integration_unavailable" });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function disconnect(account: Account, csrfToken: string) {
    if (!window.confirm(copy.integrations.disconnectConfirm.replace("{account}", account.displayName))) return;
    setBusyAccount(account.id);
    setActionError(null);
    try {
      const response = await fetch(`/api/integrations/accounts/${encodeURIComponent(account.id)}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken },
        cache: "no-store",
      });
      const body: unknown = await response.json();
      const row = record(body);
      if (!response.ok) {
        setActionError(typeof row?.error === "string" ? row.error : "integration_unavailable");
        await load();
        return;
      }
      if (row?.remote_revocation === "unconfirmed") {
        setRecentUnconfirmed((current) => current.includes(account.id) ? current : [...current, account.id]);
      }
      await load();
    } catch {
      setActionError("integration_unavailable");
    } finally {
      setBusyAccount(null);
    }
  }

  if (state.kind === "loading") {
    return <><RemindersCard /><div className="integration-message" role="status">{copy.integrations.loading}</div></>;
  }
  if (state.kind === "error") {
    return (
      <section className="integration-page" aria-labelledby="integrations-title">
        <RemindersCard />
        <div className="integration-alert error" role="alert">
          {safeMessage(errorMessages, state.code)}
          {state.canonicalOrigin && (
            <p><a href={state.canonicalOrigin}>{state.canonicalOrigin}</a></p>
          )}
        </div>
        <button className="integration-button" type="button" onClick={() => void load()}>
          {copy.integrations.retry}
        </button>
        {state.code === "client_config_missing" ||
        state.code === "client_config_unavailable" ||
        state.code === "credential_store_locked" ||
        state.code === "credential_store_unavailable" ? (
          <HostInstructions
            showClient={state.code === "client_config_missing" || state.code === "client_config_unavailable"}
            keyUnavailable={state.code === "credential_store_unavailable"}
            showKey={state.code === "credential_store_locked" || state.code === "credential_store_unavailable"}
          />
        ) : null}
      </section>
    );
  }

  const value = state.value;
  const result = new URLSearchParams(window.location.search).get("result");
  const resultMessage = result ? resultMessages[result] ?? errorMessages[result] : undefined;
  const grantMayRemain = result !== null && grantMayRemainResults[result] === true;
  const keyStatus = vaultMessages[value.vaultStatus] ?? vaultMessages.unknown;
  const canAuthorize = value.vaultStatus === "unlocked" && value.clientConfigured;
  const needsHostSetup = !value.clientConfigured || value.vaultStatus !== "unlocked";

  const hasUnavailableCredentials = value.accounts.some(
    (account) => account.credentialStatus === "unavailable",
  );
  return (
    <section className="integration-page" aria-labelledby="integrations-title">
      <RemindersCard />

      {resultMessage && <div className="integration-alert" role="status">{resultMessage}</div>}
      {grantMayRemain && (
        <div className="integration-alert warning" role="alert">
          {copy.integrations.grantMayRemain}
          <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
            {copy.integrations.officialAccess}
          </a>
        </div>
      )}
      {actionError && <div className="integration-alert error" role="alert">{safeMessage(errorMessages, actionError)}</div>}

      <section className="integration-card card" aria-labelledby="google-heading">
        <div className="integration-card-heading">
          <div>
            <h2 id="google-heading">{copy.integrations.google}</h2>
            <p>{copy.integrations.capability}</p>
            <p className="muted">{copy.integrations.identityScope}</p>
          </div>
          <span className={`integration-vault ${value.vaultStatus === "unlocked" ? "good" : "warn"}`} role="status">
            {keyStatus}
          </span>
        </div>
        <p className="integration-sync-note">{copy.integrations.syncNotice}</p>
        {needsHostSetup && (
          <HostInstructions
            showClient={!value.clientConfigured}
            showKey={value.vaultStatus !== "unlocked"}
            keyUnavailable={value.vaultStatus === "unavailable"}
          />
        )}
        {hasUnavailableCredentials && value.vaultStatus === "unlocked" && (
          <HostInstructions showKey keyUnavailable />
        )}
        <AuthorizationForm
          csrfToken={value.csrfToken}
          disabled={!canAuthorize}
          label={copy.integrations.connect}
        />
      </section>

      {value.accounts.length === 0 ? (
        <p className="integration-empty">{copy.integrations.noAccounts}</p>
      ) : (
        <div className="integration-accounts">
          {value.accounts.map((account) => {
            const usableCredential =
              account.authorizationStatus === "connected" &&
              account.credentialStatus === "available";
            const disabledAccount = ["disconnecting", "local_delete_failed"].includes(account.authorizationStatus);
            const canDisconnect = account.authorizationStatus !== "disconnected";
            return (
              <article className="integration-card card" key={account.id}>
                <div className="integration-card-heading">
                  <div className="integration-account-label">
                    <h2>{account.displayName}</h2>
                    <span className={`integration-status ${usableCredential ? "good" : "warn"}`}>
                      {statusMessages[account.authorizationStatus] ?? statusMessages.unknown}
                    </span>
                  </div>
                  <span className="integration-credential">
                    {credentialMessages[account.credentialStatus] ?? credentialMessages.unknown}
                  </span>
                </div>
                {account.capabilities.includes("google_calendar_read") && (
                  <p className="integration-capability">{copy.integrations.capability}</p>
                )}
                {account.lastErrorCode && (
                  <p className="integration-inline-error" role="status">
                    {safeMessage(errorMessages, account.lastErrorCode)}
                  </p>
                )}
                {(account.revocationUnconfirmed || recentUnconfirmed.includes(account.id)) && (
                  <div className="integration-alert warning" role="status">
                    {copy.integrations.remoteUnconfirmed}
                    <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
                      {copy.integrations.officialAccess}
                    </a>
                  </div>
                )}
                <div className="integration-actions">
                  {!disabledAccount && (
                    <AuthorizationForm
                      csrfToken={value.csrfToken}
                      accountId={account.id}
                      disabled={!canAuthorize || busyAccount === account.id}
                      label={copy.integrations.reconnect}
                    />
                  )}
                  {canDisconnect && (
                    <button
                      className="integration-button danger"
                      type="button"
                      disabled={busyAccount === account.id}
                      aria-busy={busyAccount === account.id}
                      onClick={() => void disconnect(account, value.csrfToken)}
                    >
                      {account.authorizationStatus === "disconnecting" || account.authorizationStatus === "local_delete_failed"
                        ? copy.integrations.retryDisconnect
                        : copy.integrations.disconnect}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
      <IssueIntegrationsPanel />
    </section>
  );
}

function HostInstructions({
  showClient = false,
  showKey = true,
  keyUnavailable = false,
  resetOnly = false,
}: {
  showClient?: boolean;
  showKey?: boolean;
  keyUnavailable?: boolean;
  resetOnly?: boolean;
}) {
  return (
    <aside className="integration-host-help" aria-label={copy.integrations.hostInstructions}>
      <h2>{copy.integrations.hostInstructions}</h2>
      {showClient && <p>{copy.integrations.clientInstructions}</p>}
      {showClient && <p>{copy.integrations.composeGuidance}</p>}
      {(showClient || showKey || resetOnly) && (
        <p>{copy.integrations.composeContextInstructions}</p>
      )}
      {showKey && (
        <>
          <p>{keyUnavailable ? copy.integrations.keyUnavailable : copy.integrations.keyLocked}</p>
          {!keyUnavailable && (
            <>
              <p>{copy.integrations.initKeyInstructions}</p>
              <code>{copy.integrations.initKeyCommand}</code>
            </>
          )}
          <code>{copy.integrations.unlockCommand}</code>
          <p>{copy.integrations.unlockInstructions}</p>
        </>
      )}
      {resetOnly && (
        <details className="integration-reset-help">
          <summary>{copy.integrations.resetTitle}</summary>
          <p>{copy.integrations.resetWarning}</p>
          <code>{copy.integrations.resetCommand}</code>
        </details>
      )}
      <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
        {copy.integrations.officialAccess}
      </a>
    </aside>
  );
}

type IssueConnectionView = {
  id: string;
  provider: "github" | "gitlab";
  baseUrl: string;
  instanceId: string;
  displayName: string;
  externalIdentity: string;
  enabled: boolean;
  identityActive: boolean;
  authState: string;
  credentialState: string;
  projectCredentialState: string;
  errorCode: string | null;
};

type IssueInstanceView = {
  id: string;
  provider: "github" | "gitlab";
  baseUrl: string;
  allowPrivateNetwork: boolean;
  caBundleName: string | null;
  configurationGeneration: number;
};
type IssueProjectView = { id: string; name: string };
type IssueCandidateView = { externalId: string; name: string; path: string; webPath: string };
type IssueCandidateDraft = {
  connectionId: string;
  candidate: IssueCandidateView;
  expectedRevision: number | null;
};
type IssueWorkflowValueView = { externalValue: string; label: string };
type IssueWorkflowView = {
  kind: string;
  externalId: string;
  label: string;
  scope: string;
  values: IssueWorkflowValueView[];
};
type IssueMappingView = { externalValue: string; taskStatus: string };
type IssueRepositoryView = {
  id: string;
  connectionId: string;
  instanceId: string;
  provider: "github" | "gitlab";
  externalId: string;
  name: string;
  path: string;
  projectId: string | null;
  projectName: string | null;
  workflowKind: string | null;
  workflowExternalId: string | null;
  workflowMappings: IssueMappingView[];
  configurationRevision: number;
  selected: boolean;
  state: Record<string, unknown> | null;
};
type IssueNetworkPolicyDraft = {
  allowPrivateNetwork: boolean;
  caBundleName: string;
  configurationGeneration: number;
};
type IssuePanelStatus = {
  csrfToken: string;
  keyStatus: string;
  connections: IssueConnectionView[];
  projects: IssueProjectView[];
  instances: IssueInstanceView[];
  repositories: IssueRepositoryView[];
  workflowMappingsAvailable: string[];
};


const issueCopy = copy.integrations.issues;
const issueErrors = issueCopy.errors as Record<string, string>;
const issuePhases = issueCopy.phase as Record<string, string>;
const issueConnectionStates = issueCopy.connectionState as Record<string, string>;
const issueCredentialStates = issueCopy.credentialState as Record<string, string>;
const issueWorkflowKinds = issueCopy.workflowKind as Record<string, string>;
const issueTaskStatuses: Record<string, string> = {
  backlog: copy.taskStatus.backlog,
  todo: copy.taskStatus.todo,
  in_progress: copy.taskStatus.in_progress,
  done: copy.taskStatus.done,
  canceled: copy.taskStatus.canceled,
};

function parseIssuePanelStatus(value: unknown): IssuePanelStatus {
  const row = record(value);
  if (!row || typeof row.csrf_token !== "string" || typeof row.key_status !== "string") {
    throw new Error("invalid_status");
  }
  if (
    !Array.isArray(row.connections) ||
    !Array.isArray(row.instances) ||
    !Array.isArray(row.projects) ||
    !Array.isArray(row.repositories) ||
    !Array.isArray(row.workflow_mappings_available) ||
    !row.workflow_mappings_available.every((item) => typeof item === "string")
  ) {
    throw new Error("invalid_status");
  }
  const instances = row.instances.map((entry): IssueInstanceView => {
    const item = record(entry);
    if (
      !item ||
      typeof item.id !== "string" ||
      (item.provider !== "github" && item.provider !== "gitlab") ||
      typeof item.base_url !== "string" ||
      typeof item.allow_private_network !== "boolean" ||
      !(item.ca_bundle_name === null || typeof item.ca_bundle_name === "string") ||
      typeof item.configuration_generation !== "number"
    ) throw new Error("invalid_instance");
    return {
      id: item.id,
      provider: item.provider,
      baseUrl: item.base_url,
      allowPrivateNetwork: item.allow_private_network,
      caBundleName: item.ca_bundle_name,
      configurationGeneration: item.configuration_generation,
    };
  });
  const connections = row.connections.map((entry): IssueConnectionView => {
    const item = record(entry);
    if (
      !item ||
      typeof item.id !== "string" ||
      (item.provider !== "github" && item.provider !== "gitlab") ||
      typeof item.instance_id !== "string" ||
      typeof item.base_url !== "string" ||
      typeof item.display_name !== "string" ||
      typeof item.external_identity !== "string" ||
      typeof item.enabled !== "boolean" ||
      typeof item.identity_active !== "boolean" ||
      typeof item.auth_state !== "string" ||
      typeof item.credential_state !== "string" ||
      typeof item.project_credential_state !== "string" ||
      !(item.error_code === null || typeof item.error_code === "string")
    ) throw new Error("invalid_connection");
    return {
      id: item.id,
      provider: item.provider,
      baseUrl: item.base_url,
      instanceId: item.instance_id,
      displayName: item.display_name,
      externalIdentity: item.external_identity,
      enabled: item.enabled,
      identityActive: item.identity_active,
      authState: item.auth_state,
      credentialState: item.credential_state,
      projectCredentialState: item.project_credential_state,
      errorCode: item.error_code,
    };
  });
  const projects = row.projects.map((entry): IssueProjectView => {
    const item = record(entry);
    if (!item || typeof item.id !== "string" || typeof item.name !== "string") {
      throw new Error("invalid_project");
    }
    return { id: item.id, name: item.name };
  });
  const repositories = row.repositories.map((entry): IssueRepositoryView => {
    const item = record(entry);
    if (
      !item ||
      typeof item.id !== "string" ||
      typeof item.connection_id !== "string" ||
      typeof item.instance_id !== "string" ||
      (item.provider !== "github" && item.provider !== "gitlab") ||
      typeof item.external_id !== "string" ||
      typeof item.name !== "string" ||
      typeof item.path !== "string" ||
      !(item.project_id === null || typeof item.project_id === "string") ||
      !(item.project_name === null || typeof item.project_name === "string") ||
      !(item.workflow_kind === null || typeof item.workflow_kind === "string") ||
      !(item.workflow_external_id === null || typeof item.workflow_external_id === "string") ||
      !Array.isArray(item.workflow_mappings) ||
      typeof item.configuration_revision !== "number" ||
      typeof item.selected !== "boolean"
    ) throw new Error("invalid_repository");
    const workflowMappings = item.workflow_mappings.map((mapping): IssueMappingView => {
      const value = record(mapping);
      if (!value || typeof value.external_value !== "string" || typeof value.task_status !== "string") {
        throw new Error("invalid_mapping");
      }
      return { externalValue: value.external_value, taskStatus: value.task_status };
    });
    return {
      id: item.id,
      connectionId: item.connection_id,
      instanceId: item.instance_id,
      provider: item.provider,
      externalId: item.external_id,
      name: item.name,
      path: item.path,
      projectId: item.project_id,
      projectName: item.project_name,
      workflowKind: item.workflow_kind,
      workflowExternalId: item.workflow_external_id,
      workflowMappings,
      configurationRevision: item.configuration_revision,
      selected: item.selected,
      state: record(item.state),
    };
  });
  return {
    csrfToken: row.csrf_token,
    keyStatus: row.key_status,
    instances,
    connections,
    projects,
    repositories,
    workflowMappingsAvailable: row.workflow_mappings_available,
  };
}

function parseIssueCandidates(value: unknown): IssueCandidateView[] {
  const row = record(value);
  if (!row || !Array.isArray(row.repositories)) throw new Error("provider_response_invalid");
  return row.repositories.map((entry): IssueCandidateView => {
    const item = record(entry);
    if (
      !item ||
      typeof item.external_id !== "string" ||
      typeof item.name !== "string" ||
      typeof item.path !== "string" ||
      typeof item.web_path !== "string"
    ) throw new Error("provider_response_invalid");
    return {
      externalId: item.external_id,
      name: item.name,
      path: item.path,
      webPath: item.web_path,
    };
  });
}

function parseIssueWorkflows(value: unknown): { workflows: IssueWorkflowView[]; diagnostics: string[] } {
  const row = record(value);
  if (!row || !Array.isArray(row.workflows) || !Array.isArray(row.diagnostics)) {
    throw new Error("provider_response_invalid");
  }
  const workflows = row.workflows.map((entry): IssueWorkflowView => {
    const item = record(entry);
    if (
      !item ||
      typeof item.kind !== "string" ||
      typeof item.external_id !== "string" ||
      typeof item.label !== "string" ||
      typeof item.scope !== "string" ||
      !Array.isArray(item.values)
    ) throw new Error("provider_response_invalid");
    const values = item.values.map((value): IssueWorkflowValueView => {
      const option = record(value);
      if (!option || typeof option.external_value !== "string" || typeof option.label !== "string") {
        throw new Error("provider_response_invalid");
      }
      return { externalValue: option.external_value, label: option.label };
    });
    return {
      kind: item.kind,
      externalId: item.external_id,
      label: item.label,
      scope: item.scope,
      values,
    };
  });
  const diagnostics = row.diagnostics.filter((entry): entry is string => typeof entry === "string");
  return { workflows, diagnostics };
}

function issueErrorMessage(code: string | null | undefined): string {
  return code ? issueErrors[code] ?? issueErrors.integration_unavailable : issueErrors.integration_unavailable;
}

function formatIssueTimestamp(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) return null;
  return new Intl.DateTimeFormat("pl-PL", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(timestamp);
}

function formatIssueElapsed(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return null;
  const elapsedSeconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
  const formatter = new Intl.RelativeTimeFormat("pl-PL", { numeric: "auto" });
  if (elapsedSeconds < 60) return formatter.format(-elapsedSeconds, "second");
  if (elapsedSeconds < 3_600) return formatter.format(-Math.floor(elapsedSeconds / 60), "minute");
  if (elapsedSeconds < 86_400) return formatter.format(-Math.floor(elapsedSeconds / 3_600), "hour");
  return formatter.format(-Math.floor(elapsedSeconds / 86_400), "day");
}

function issueScopeIsStale(state: Record<string, unknown> | null, scope: "issue" | "workflow"): boolean {
  if (!state) return true;
  const prefix = scope === "issue" ? "issue" : "workflow";
  const phase = state[`${prefix}_phase`];
  const complete = scope === "issue"
    ? state.issues_complete === true && state.eligibility_complete === true
    : state.workflow_complete === true;
  const success = state[`${prefix}_last_success_at`];
  const timestamp = typeof success === "string" ? Date.parse(success) : Number.NaN;
  return phase !== "ready" || !complete || state[`${prefix}_error_code`] !== null ||
    !Number.isFinite(timestamp) || Date.now() - timestamp > 300_000;
}

function repositoryBriefReadiness(repository: IssueRepositoryView): keyof typeof issueCopy.sourceReadiness {
  if (!repository.selected) return "notSelected";
  if (!repository.projectId) return "configurationRequired";
  if (!repository.workflowKind) return "workflowRequired";
  if (!repository.workflowMappings.some((mapping) => mapping.taskStatus === "in_progress")) {
    return "inProgressRequired";
  }
  if (!repository.state || repository.state.issue_phase === "pending" || repository.state.workflow_phase === "pending") {
    return "pending";
  }
  if (issueScopeIsStale(repository.state, "issue") || issueScopeIsStale(repository.state, "workflow")) {
    return "partial";
  }
  return "ready";
}


async function issueRequest(
  path: string,
  csrfToken: string,
  method: "POST" | "PUT" | "DELETE",
  body?: Record<string, unknown>,
): Promise<unknown> {
  const response = await fetch(path, {
    method,
    headers: {
      "X-CoS-Request": "integrations",
      "X-CSRF-Token": csrfToken,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    credentials: "same-origin",
  });
  const value: unknown = await response.json();
  const row = record(value);
  if (!response.ok) {
    throw new Error(typeof row?.error === "string" ? row.error : "integration_unavailable");
  }
  return value;
}

type IssueProvider = "github" | "gitlab";

type IssueConnectionSubmission = {
  provider: IssueProvider;
  baseUrl: string;
  apiRoot: string;
  webRoot: string;
  issueToken: string;
  projectToken: string | null;
  allowPrivateNetwork: boolean;
  caBundleName: string | null;
};

type IssueConnectionEndpoints = Pick<IssueConnectionSubmission, "baseUrl" | "apiRoot" | "webRoot">;

function gitlabConnectionEndpoints(rawAddress: string): IssueConnectionEndpoints | null {
  if (/[\u0000-\u001f\u007f-\u009f]/u.test(rawAddress)) return null;
  let address = rawAddress.trim();
  if (!address.startsWith("https://") || /[\s\\?#]/u.test(address)) return null;
  if (address.endsWith("/")) address = address.slice(0, -1);

  const parts = /^https:\/\/([^/]+)(\/.*)?$/u.exec(address);
  if (!parts) return null;
  const authority = parts[1];
  const path = parts[2] ?? "";
  if (
    authority.includes("@") ||
    authority.includes("%") ||
    path.endsWith("/") ||
    /%2f|%5c/iu.test(path)
  ) {
    return null;
  }

  let decodedPath: string;
  try {
    decodedPath = decodeURIComponent(path);
  } catch {
    return null;
  }
  if (
    /[\u0000-\u001f\u007f-\u009f]/u.test(decodedPath) ||
    decodedPath.includes("\\") ||
    decodedPath.split("/").some((part) => part === "." || part === "..")
  ) {
    return null;
  }

  let port: string | null = null;
  if (authority.startsWith("[")) {
    const closingBracket = authority.indexOf("]");
    if (closingBracket < 0) return null;
    const suffix = authority.slice(closingBracket + 1);
    if (suffix) {
      if (!suffix.startsWith(":")) return null;
      port = suffix.slice(1);
    }
  } else {
    const colon = authority.lastIndexOf(":");
    if (colon >= 0) port = authority.slice(colon + 1);
  }
  if (port !== null) {
    if (!/^\d+$/u.test(port)) return null;
    const numericPort = Number(port);
    if (!Number.isSafeInteger(numericPort) || numericPort > 65535 || numericPort === 443) return null;
  }

  try {
    const parsed = new URL(address);
    if (
      parsed.protocol !== "https:" ||
      !parsed.hostname ||
      parsed.username !== "" ||
      parsed.password !== ""
    ) {
      return null;
    }
  } catch {
    return null;
  }

  return {
    baseUrl: address,
    apiRoot: `${address}/api/v4`,
    webRoot: address,
  };
}

function IssueConnectionForm({
  provider,
  disabled,
  onSubmit,
}: {
  provider: IssueProvider;
  disabled: boolean;
  onSubmit: (values: IssueConnectionSubmission) => Promise<boolean>;
}) {
  const [baseUrl, setBaseUrl] = useState("https://gitlab.com");
  const [issueToken, setIssueToken] = useState("");
  const [projectToken, setProjectToken] = useState("");
  const [privateNetwork, setPrivateNetwork] = useState(false);
  const [caBundleName, setCaBundleName] = useState("");
  const [addressError, setAddressError] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const mountedRef = useRef(false);
  const secretsRef = useRef({ issueToken: "", projectToken: "" });

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      secretsRef.current = { issueToken: "", projectToken: "" };
    };
  }, []);

  const endpoints = provider === "github"
    ? {
        baseUrl: "https://github.com",
        apiRoot: "https://api.github.com",
        webRoot: "https://github.com",
      }
    : gitlabConnectionEndpoints(baseUrl);
  const formDisabled = disabled || submitting;
  const addressErrorId = `issue-${provider}-address-error`;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current || disabled) return;
    submittingRef.current = true;
    setSubmitting(true);
    setAddressError(false);
    let accepted = false;
    let clearSecrets = false;
    try {
      if (provider === "gitlab" && !endpoints) {
        setAddressError(true);
        clearSecrets = true;
        return;
      }
      if (!endpoints) return;
      accepted = await onSubmit({
        provider,
        ...endpoints,
        issueToken: secretsRef.current.issueToken,
        projectToken: provider === "github" && secretsRef.current.projectToken
          ? secretsRef.current.projectToken
          : null,
        allowPrivateNetwork: provider === "gitlab" && privateNetwork,
        caBundleName: provider === "gitlab" ? caBundleName.trim() || null : null,
      });
      clearSecrets = accepted;
    } finally {
      if (clearSecrets) {
        secretsRef.current = { issueToken: "", projectToken: "" };
      }
      submittingRef.current = false;
      if (mountedRef.current) {
        if (clearSecrets) {
          setIssueToken("");
          setProjectToken("");
        }
        setSubmitting(false);
      }
    }
  }

  return (
    <form className="issue-form" onSubmit={(event) => void submit(event)}>
      {provider === "gitlab" ? (
        <label>
          {issueCopy.baseUrl}
          <input
            type="text"
            autoComplete="url"
            autoCapitalize="none"
            spellCheck={false}
            value={baseUrl}
            disabled={formDisabled}
            aria-invalid={addressError}
            aria-describedby={addressError ? addressErrorId : undefined}
            onChange={(event) => {
              setBaseUrl(event.target.value);
              setAddressError(false);
            }}
          />
        </label>
      ) : (
        <p className="issue-help issue-provider-identity">{issueCopy.githubIdentity}</p>
      )}
      <label>
        {issueCopy.issueToken}
        <input
          type="password"
          autoComplete="new-password"
          value={issueToken}
          disabled={formDisabled}
          onChange={(event) => {
            secretsRef.current.issueToken = event.target.value;
            setIssueToken(event.target.value);
          }}
          required
        />
      </label>
      <p className="issue-help">{provider === "github" ? issueCopy.githubIssueHelp : issueCopy.gitlabTokenHelp}</p>
      {provider === "github" && (
        <>
          <p className="issue-help">{issueCopy.projectTokenHelp}</p>
          <p className="issue-help">{issueCopy.projectTokenDiscovery}</p>
        </>
      )}
      {addressError && <p id={addressErrorId} className="issue-address-error" role="alert">{issueCopy.invalidInstanceAddress}</p>}
      <details className="issue-connection-advanced">
        <summary>{issueCopy.advancedSettings}</summary>
        {provider === "github" ? (
          <label>
            {issueCopy.projectToken}
            <input
              type="password"
              autoComplete="new-password"
              value={projectToken}
              disabled={formDisabled}
              onChange={(event) => {
                secretsRef.current.projectToken = event.target.value;
                setProjectToken(event.target.value);
              }}
            />
          </label>
        ) : (
          <>
            <label className="issue-checkbox">
              <input
                type="checkbox"
                checked={privateNetwork}
                disabled={formDisabled}
                onChange={(event) => setPrivateNetwork(event.target.checked)}
              />
              {issueCopy.allowPrivate}
            </label>
            <p className="issue-help">{issueCopy.privateNetworkHelp}</p>
            <label>
              {issueCopy.caBundle}
              <input
                type="text"
                value={caBundleName}
                disabled={formDisabled}
                onChange={(event) => setCaBundleName(event.target.value)}
                autoComplete="off"
              />
            </label>
          </>
        )}
        <div className="issue-derived-endpoints">
          <h3>{issueCopy.derivedEndpoints}</h3>
          {endpoints ? (
            <>
              <label>
                {issueCopy.apiRoot}
                <input type="text" value={endpoints.apiRoot} readOnly />
              </label>
              <label>
                {issueCopy.webRoot}
                <input type="text" value={endpoints.webRoot} readOnly />
              </label>
            </>
          ) : (
            <p className="issue-help">{issueCopy.endpointPreviewUnavailable}</p>
          )}
        </div>
      </details>
      <div className="integration-actions">
        <button
          className="integration-button primary"
          type="submit"
          disabled={formDisabled}
          aria-busy={submitting}
        >
          {submitting ? issueCopy.connecting : issueCopy.connect}
        </button>
      </div>
    </form>
  );
}

function IssueIntegrationsPanel() {
  const [status, setStatus] = useState<IssuePanelStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<{ provider: IssueProvider; code: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [busyProvider, setBusyProvider] = useState<IssueProvider | null>(null);
  const [discovered, setDiscovered] = useState<Record<string, IssueCandidateView[]>>({});
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [openCandidate, setOpenCandidate] = useState<IssueCandidateDraft | null>(null);
  const [workflows, setWorkflows] = useState<IssueWorkflowView[]>([]);
  const [workflowDiagnostics, setWorkflowDiagnostics] = useState<string[]>([]);
  const [workflowChoice, setWorkflowChoice] = useState("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [projectChoice, setProjectChoice] = useState("");
  const [newProjectName, setNewProjectName] = useState("");
  const [projectCredentialInput, setProjectCredentialInput] = useState<Record<string, string>>({});
  const [policyDrafts, setPolicyDrafts] = useState<Record<string, IssueNetworkPolicyDraft>>({});
  const statusRef = useRef<IssuePanelStatus | null>(null);
  const statusGeneration = useRef(0);
  const statusController = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const busyRef = useRef<string | null>(null);
  const candidateSelectRef = useRef<HTMLSelectElement | null>(null);
  const candidateGeneration = useRef(0);

  const load = useCallback(async () => {
    const generation = ++statusGeneration.current;
    statusController.current?.abort();
    const controller = new AbortController();
    statusController.current = controller;
    try {
      const response = await fetch("/api/integrations/issues", {
        signal: controller.signal,
        headers: { "X-CoS-Request": "integrations" },
        cache: "no-store",
        credentials: "same-origin",
      });
      const value: unknown = await response.json();
      if (!mounted.current || generation !== statusGeneration.current) return;
      const row = record(value);
      if (!response.ok) {
        setLoadError(typeof row?.error === "string" ? row.error : "integration_unavailable");
        return;
      }
      const parsed = parseIssuePanelStatus(value);
      const previous = statusRef.current;
      statusRef.current = parsed;
      setStatus(parsed);
      setPolicyDrafts((current) => {
        const next: Record<string, IssueNetworkPolicyDraft> = {};
        for (const instance of parsed.instances) {
          const oldInstance = previous?.instances.find((item) => item.id === instance.id);
          const draft = current[instance.id];
          const edited = oldInstance && draft && (
            draft.allowPrivateNetwork !== oldInstance.allowPrivateNetwork ||
            draft.caBundleName !== (oldInstance.caBundleName ?? "")
          );
          next[instance.id] = edited
            ? draft
            : {
                allowPrivateNetwork: instance.allowPrivateNetwork,
                caBundleName: instance.caBundleName ?? "",
                configurationGeneration: instance.configurationGeneration,
              };
        }
        return next;
      });
      setLoadError(null);
    } catch {
      if (mounted.current && generation === statusGeneration.current && !controller.signal.aborted) {
        setLoadError("integration_unavailable");
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void load();
    const refresh = () => {
      if (document.visibilityState === "visible" && busyRef.current === null) void load();
    };
    const interval = window.setInterval(refresh, 30_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      mounted.current = false;
      statusGeneration.current += 1;
      statusController.current?.abort();
      candidateGeneration.current += 1;
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", refresh);
      setProjectCredentialInput({});
    };
  }, [load]);

  const closeCandidate = useCallback(() => {
    const opener = candidateSelectRef.current;
    candidateGeneration.current += 1;
    setOpenCandidate(null);
    window.requestAnimationFrame(() => {
      if (opener?.isConnected) opener.focus();
    });
  }, []);

  useEffect(() => {
    if (!openCandidate) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeCandidate();
      }
    };
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [closeCandidate, openCandidate]);

  async function runAction(key: string, provider: IssueProvider, action: () => Promise<void>): Promise<boolean> {
    if (busyRef.current !== null) return false;
    busyRef.current = key;
    setBusy(key);
    setBusyProvider(provider);
    setActionError(null);
    statusController.current?.abort();
    statusGeneration.current += 1;
    try {
      await action();
      if (mounted.current) await load();
    } catch (error) {
      if (mounted.current) {
        setActionError({
          provider,
          code: error instanceof Error ? error.message : "integration_unavailable",
        });
        await load();
      }
    } finally {
      busyRef.current = null;
      if (mounted.current) {
        setBusy(null);
        setBusyProvider(null);
      }
    }
    return true;
  }

  async function connect(values: IssueConnectionSubmission): Promise<boolean> {
    const current = statusRef.current;
    if (!current || busyRef.current !== null) return false;
    return runAction("connect", values.provider, async () => {
      await issueRequest("/api/integrations/issues/connections", current.csrfToken, "POST", {
        provider: values.provider,
        base_url: values.baseUrl,
        api_root: values.apiRoot,
        web_root: values.webRoot,
        issue_token: values.issueToken,
        project_token: values.projectToken,
        allow_private_network: values.allowPrivateNetwork,
        ca_bundle_name: values.caBundleName,
      });
    });
  }

  async function discoverRepositories(connection: IssueConnectionView) {
    const current = statusRef.current;
    if (!current) return;
    await runAction(`discover:${connection.id}`, connection.provider, async () => {
      const value = await issueRequest(
        "/api/integrations/issues/repositories/discover",
        current.csrfToken,
        "POST",
        { connection_id: connection.id },
      );
      if (mounted.current) {
        const candidates = parseIssueCandidates(value);
        setDiscovered((previous) => ({ ...previous, [connection.id]: candidates }));
        setOwners((previous) => candidates.some((item) => item.path.split("/")[0] === previous[connection.id])
          ? previous : { ...previous, [connection.id]: "" });
        if (openCandidate?.connectionId === connection.id &&
            !candidates.some((item) => item.externalId === openCandidate.candidate.externalId)) {
          closeCandidate();
        }
      }
    });
  }

  async function discoverWorkflow(connectionId: string, candidate: IssueCandidateView) {
    const current = statusRef.current;
    const connection = current?.connections.find((item) => item.id === connectionId);
    if (!current || !connection) return;
    const editorGeneration = candidateGeneration.current;
    await runAction(`workflow:${connectionId}:${candidate.externalId}`, connection.provider, async () => {
      const value = await issueRequest(
        "/api/integrations/issues/workflows/discover",
        current.csrfToken,
        "POST",
        { connection_id: connectionId, external_id: candidate.externalId, path: candidate.path },
      );
      if (!mounted.current || candidateGeneration.current !== editorGeneration) return;
      const parsed = parseIssueWorkflows(value);
      const connection = current.connections.find((item) => item.id === connectionId);
      const existing = current.repositories.find(
        (repository) => repository.instanceId === connection?.instanceId &&
          repository.externalId === candidate.externalId,
      );
      const selectedIndex = existing
        ? parsed.workflows.findIndex(
            (workflow) => workflow.kind === existing.workflowKind &&
              workflow.externalId === existing.workflowExternalId,
          )
        : -1;
      setWorkflows(parsed.workflows);
      setWorkflowDiagnostics(parsed.diagnostics);
      setWorkflowChoice(selectedIndex >= 0 ? String(selectedIndex) : "");
      setMapping(selectedIndex >= 0
        ? Object.fromEntries(existing?.workflowMappings.map((item) => [item.externalValue, item.taskStatus]) ?? [])
        : {});
    });
  }

  async function saveRepository() {
    const current = statusRef.current;
    const draft = openCandidate;
    const connection = current?.connections.find((item) => item.id === draft?.connectionId);
    if (!current || !draft || !connection) return;
    const editorGeneration = candidateGeneration.current;
    const { connectionId, candidate } = draft;
    const choice = workflowChoice === "" ? null : workflows[Number(workflowChoice)] ?? null;
    const mappings = choice
      ? choice.values.flatMap((value) => mapping[value.externalValue]
        ? [{ external_value: value.externalValue, task_status: mapping[value.externalValue] }]
        : [])
      : [];
    const requestBody: Record<string, unknown> = {
      connection_id: connectionId,
      external_id: candidate.externalId,
      path: candidate.path,
      project_id: newProjectName.trim() ? null : projectChoice || null,
      new_project_name: newProjectName.trim() || null,
      workflow_kind: choice?.kind ?? null,
      workflow_external_id: choice?.externalId ?? null,
      workflow_mappings: mappings,
    };
    if (draft.expectedRevision !== null) requestBody.expected_revision = draft.expectedRevision;
    await runAction(`configure:${candidate.externalId}`, connection.provider, async () => {
      await issueRequest(
        "/api/integrations/issues/repositories/configuration",
        current.csrfToken,
        "PUT",
        requestBody,
      );
      if (!mounted.current || candidateGeneration.current !== editorGeneration) return;
      closeCandidate();
      setWorkflows([]);
      setWorkflowDiagnostics([]);
      setNewProjectName("");
      setProjectChoice("");
    });
  }

  async function reloadRepositoryConfiguration() {
    const current = statusRef.current;
    const draft = openCandidate;
    if (!current || !draft) return;
    const connection = current.connections.find((item) => item.id === draft.connectionId);
    const latest = current.repositories.find(
      (repository) => repository.instanceId === connection?.instanceId &&
        repository.externalId === draft.candidate.externalId,
    );
    if (!connection || !latest) return;
    const editorGeneration = candidateGeneration.current;
    await runAction(`reload-config:${latest.id}`, connection.provider, async () => {
      const value = await issueRequest(
        "/api/integrations/issues/workflows/discover",
        current.csrfToken,
        "POST",
        {
          connection_id: connection.id,
          external_id: draft.candidate.externalId,
          path: draft.candidate.path,
        },
      );
      if (!mounted.current || candidateGeneration.current !== editorGeneration) return;
      const parsed = parseIssueWorkflows(value);
      const selectedIndex = parsed.workflows.findIndex(
        (workflow) => workflow.kind === latest.workflowKind &&
          workflow.externalId === latest.workflowExternalId,
      );
      setWorkflows(parsed.workflows);
      setWorkflowDiagnostics(parsed.diagnostics);
      setWorkflowChoice(selectedIndex >= 0 ? String(selectedIndex) : "");
      setMapping(Object.fromEntries(
        latest.workflowMappings.map((item) => [item.externalValue, item.taskStatus]),
      ));
      setProjectChoice(latest.projectId ?? "");
      setNewProjectName("");
      setOpenCandidate((previous) =>
        previous ? { ...previous, expectedRevision: latest.configurationRevision } : previous,
      );
    });
  }

  async function setRepositorySelected(repository: IssueRepositoryView, enabled: boolean) {
    const current = statusRef.current;
    const connection = current?.connections.find((item) => item.id === repository.connectionId);
    if (!current || !connection) return;
    if (!enabled && !window.confirm(issueCopy.confirmDeselect
      .replace("{repository}", repository.path)
      .replace("{account}", connection.displayName))) return;
    await runAction(`select:${repository.id}`, connection.provider, async () => {
      await issueRequest(
        "/api/integrations/issues/repositories/selection",
        current.csrfToken,
        "PUT",
        { connection_id: repository.connectionId, repository_id: repository.id, enabled },
      );
    });
  }

  async function refreshConnection(connection: IssueConnectionView) {
    const current = statusRef.current;
    if (!current) return;
    await runAction(`refresh:${connection.id}`, connection.provider, async () => {
      await issueRequest(
        `/api/integrations/issues/connections/${encodeURIComponent(connection.id)}/refresh`,
        current.csrfToken,
        "POST",
      );
    });
  }

  async function disconnect(connection: IssueConnectionView) {
    const current = statusRef.current;
    if (!current || !window.confirm(issueCopy.confirmDisconnect.replace("{account}", connection.displayName))) return;
    await runAction(`disconnect:${connection.id}`, connection.provider, async () => {
      await issueRequest(
        `/api/integrations/issues/connections/${encodeURIComponent(connection.id)}`,
        current.csrfToken,
        "DELETE",
      );
    });
  }

  async function saveProjectCredential(connection: IssueConnectionView) {
    const current = statusRef.current;
    const token = projectCredentialInput[connection.id] ?? "";
    if (!current || !token) return;
    await runAction(`project-token:${connection.id}`, connection.provider, async () => {
      try {
        await issueRequest(
          `/api/integrations/issues/connections/${encodeURIComponent(connection.id)}/github-project-credential`,
          current.csrfToken,
          "POST",
          { token },
        );
      } finally {
        if (mounted.current) {
          setProjectCredentialInput((previous) => ({ ...previous, [connection.id]: "" }));
        }
      }
    });
  }

  async function saveNetworkPolicy(instance: IssueInstanceView) {
    const current = statusRef.current;
    if (!current) return;
    const draft = policyDrafts[instance.id] ?? {
      allowPrivateNetwork: instance.allowPrivateNetwork,
      caBundleName: instance.caBundleName ?? "",
      configurationGeneration: instance.configurationGeneration,
    };
    await runAction(`policy:${instance.id}`, "gitlab", async () => {
      const value = await issueRequest(
        `/api/integrations/issues/instances/${encodeURIComponent(instance.id)}/network-policy`,
        current.csrfToken,
        "PUT",
        {
          allow_private_network: draft.allowPrivateNetwork,
          ca_bundle_name: draft.caBundleName.trim() || null,
          expected_configuration_generation: draft.configurationGeneration,
        },
      );
      if (!mounted.current) return;
      const row = record(value);
      if (typeof row?.configuration_generation !== "number") {
        throw new Error("integration_unavailable");
      }
      setPolicyDrafts((previous) => {
        const currentDraft = previous[instance.id] ?? draft;
        return {
          ...previous,
          [instance.id]: {
            ...currentDraft,
            configurationGeneration: row.configuration_generation as number,
          },
        };
      });
    });
  }

  const phaseLabel = (phase: unknown) =>
    typeof phase === "string" ? issuePhases[phase] ?? issuePhases.pending : issuePhases.pending;
  const errorText = (code: unknown) =>
    typeof code === "string" ? issueErrorMessage(code) : "";


  const issueProviders: IssueProvider[] = ["github", "gitlab"];

  return (
    <div className="issue-integration-panel">
      <div className="issue-integration-global">
        <p className="muted" role="status">{issueCopy.refreshStatus}</p>
        <p className="muted">{issueCopy.localOnly}</p>
        {loadError && (
          <div className="integration-alert error" role="alert">
            {issueErrorMessage(loadError)}
            <button className="integration-button" type="button" onClick={() => void load()}>{copy.integrations.retry}</button>
          </div>
        )}
        {status && loadError && (
          <p className="integration-alert warning">{issueCopy.statusStale}</p>
        )}
        <p className="integration-credential" role="status">
          {issueCopy.state}: {status ? vaultMessages[status.keyStatus] ?? vaultMessages.unknown : "—"}
        </p>
      </div>
      <div className="issue-provider-cards">
        {issueProviders.map((provider) => {
          const providerCopy = provider === "github"
            ? {
                title: issueCopy.githubTitle,
                description: issueCopy.githubDescription,
                reconnect: issueCopy.reconnectGitHub,
                empty: issueCopy.noGitHubConnections,
              }
            : {
                title: issueCopy.gitlabTitle,
                description: issueCopy.gitlabDescription,
                reconnect: issueCopy.reconnectGitLab,
                empty: issueCopy.noGitLabConnections,
              };
          const providerConnections = (status?.connections ?? []).filter(
            (connection) => connection.provider === provider,
          );
          const providerRepositories = (status?.repositories ?? []).filter(
            (repository) => repository.provider === provider,
          );
          const providerTitleId = `issue-${provider}-title`;
          return (
            <section
              className="integration-card card issue-provider-card"
              aria-labelledby={providerTitleId}
              key={provider}
            >
              <h2 id={providerTitleId}>{providerCopy.title}</h2>
              <p>{providerCopy.description}</p>
              {actionError?.provider === provider && (
                <div className="integration-alert error" role="alert">
                  {issueErrorMessage(actionError.code)}
                </div>
              )}
              {busyProvider === provider && busy !== null && (
                <p className="muted" role="status">
                  {issueCopy.working.replace("{provider}", providerCopy.title)}
                </p>
              )}
              <IssueConnectionForm
                key={provider}
                provider={provider}
                disabled={!status || busy !== null}
                onSubmit={connect}
              />
              {providerConnections.length > 0 && <h3>{issueCopy.connections}</h3>}
              <div className="integration-accounts">
                {providerConnections.map((connection, connectionIndex) => {
          const connectionRepositories = providerRepositories.filter(
            (repository) => repository.connectionId === connection.id,
          );
          const instance = status?.instances.find((item) => item.id === connection.instanceId);
          const candidates = discovered[connection.id] ?? [];
          const connectionCanRead = connection.authState === "connected" &&
            connection.enabled && connection.identityActive && connection.credentialState === "stored";
          const hasDiscovery = Object.prototype.hasOwnProperty.call(discovered, connection.id);
          const policyDraft = instance
            ? policyDrafts[instance.id] ?? {
                allowPrivateNetwork: instance.allowPrivateNetwork,
                caBundleName: instance.caBundleName ?? "",
                configurationGeneration: instance.configurationGeneration,
              }
            : null;
          return (
            <article className="integration-card card" key={connection.id}>
              <div className="integration-card-heading">
                <div>
                  <h3>{connection.displayName} · {connection.provider === "github" ? issueCopy.github : issueCopy.gitlab}</h3>
                  <p>{connection.baseUrl}</p>
                  <p>{issueCopy.identityId}: {connection.externalIdentity}</p>
                </div>
                <span className={`integration-status ${connection.authState === "connected" ? "good" : "warn"}`}>
                  {issueConnectionStates[connection.authState] ?? issueConnectionStates.unknown}
                </span>
              </div>
              {connection.errorCode && <p className="integration-inline-error">{errorText(connection.errorCode)}</p>}
              <p>{issueCopy.issueToken}: {issueCredentialStates[connection.credentialState] ?? issueCredentialStates.unknown}</p>
              {!connectionCanRead && <p className="integration-alert warning">{providerCopy.reconnect}</p>}
              {connection.provider === "gitlab" && instance && policyDraft &&
                providerConnections.findIndex((item) => item.instanceId === instance.id) === connectionIndex && (
                <div className="issue-policy">
                  <label className="issue-checkbox">
                    <input
                      type="checkbox"
                      disabled={busy !== null}
                      checked={policyDraft.allowPrivateNetwork}
                      onChange={(event) =>
                        setPolicyDrafts((current) => ({
                          ...current,
                          [instance.id]: {
                            ...policyDraft,
                            allowPrivateNetwork: event.target.checked,
                          },
                        }))
                      }
                    />
                    {issueCopy.allowPrivate}
                  </label>
                  <label>
                    {issueCopy.caBundle}
                    <input
                      value={policyDraft.caBundleName}
                      disabled={busy !== null}
                      onChange={(event) =>
                        setPolicyDrafts((current) => ({
                          ...current,
                          [instance.id]: { ...policyDraft, caBundleName: event.target.value },
                        }))
                      }
                    />
                  </label>
                  <button
                    className="integration-button"
                    type="button"
                    disabled={busy !== null}
                    onClick={() => void saveNetworkPolicy(instance)}
                  >
                    {issueCopy.saveConfiguration}
                  </button>
                  {policyDraft.configurationGeneration !== instance.configurationGeneration && (
                    <div className="integration-alert warning">
                      <p>{issueCopy.policyConflict}</p>
                      <button
                        className="integration-button"
                        disabled={busy !== null}
                        type="button"
                        onClick={() => {
                          setPolicyDrafts((current) => ({
                            ...current,
                            [instance.id]: {
                              allowPrivateNetwork: instance.allowPrivateNetwork,
                              caBundleName: instance.caBundleName ?? "",
                              configurationGeneration: instance.configurationGeneration,
                            },
                          }));
                          setActionError(null);
                        }}
                      >
                        {issueCopy.reloadConfiguration}
                      </button>
                    </div>
                  )}
                </div>
              )}
              {connection.provider === "github" && (
                <>
                  <p>{issueCopy.projectToken}: {issueCredentialStates[connection.projectCredentialState] ?? issueCredentialStates.unknown}</p>
                  <form
                    className="issue-project-token-form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void saveProjectCredential(connection);
                    }}
                  >
                    <label>
                      {issueCopy.projectToken}
                      <input
                        type="password"
                        autoComplete="new-password"
                        value={projectCredentialInput[connection.id] ?? ""}
                        disabled={busy !== null}
                        onChange={(event) =>
                          setProjectCredentialInput((current) => ({ ...current, [connection.id]: event.target.value }))
                        }
                      />
                    </label>
                    <p className="issue-help">{issueCopy.projectTokenHelp}</p>
                    <button
                      className="integration-button"
                      type="submit"
                      disabled={busy !== null || !connectionCanRead || !(projectCredentialInput[connection.id] ?? "")}
                    >
                      {issueCopy.saveProjectToken}
                    </button>
                  </form>
                </>
              )}
              <div className="integration-actions">
                <button
                  className="integration-button"
                  type="button"
                  disabled={busy !== null || !connectionCanRead}
                  onClick={() => void discoverRepositories(connection)}
                >
                  {busy === `discover:${connection.id}` ? issueCopy.discovering : issueCopy.discover}
                </button>
                <button
                  className="integration-button"
                  type="button"
                  disabled={busy !== null || !connectionCanRead || !connectionRepositories.some((repository) => repository.selected)}
                  onClick={() => void refreshConnection(connection)}
                >
                  {issueCopy.refresh}
                </button>
                <button
                  className="integration-button danger"
                  type="button"
                  disabled={busy !== null || (connection.authState === "disconnected" && connection.errorCode !== "local_delete_failed")}
                  onClick={() => void disconnect(connection)}
                >
                  {connection.errorCode === "local_delete_failed" ? copy.integrations.retryDisconnect : issueCopy.disconnect}
                </button>
              </div>
              {!hasDiscovery && <p className="muted">{issueCopy.repositoriesNotDiscovered}</p>}
              {hasDiscovery && candidates.length > 0 && (
                <div className="issue-repository-picker">
                  <label>
                    {issueCopy.owner}
                    <select value={owners[connection.id] ?? ""} onChange={(event) => {
                      setOwners((previous) => ({ ...previous, [connection.id]: event.target.value }));
                      if (openCandidate?.connectionId === connection.id) closeCandidate();
                    }}>
                      <option value="">{issueCopy.chooseOwner}</option>
                      {[...new Set(candidates.map((candidate) => candidate.path.split("/")[0]))].map((owner) => (
                        <option value={owner} key={owner}>{owner}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {issueCopy.repository}
                    <select
                      disabled={!owners[connection.id]}
                      value={openCandidate?.connectionId === connection.id ? openCandidate.candidate.externalId : ""}
                      onChange={(event) => {
                        const candidate = candidates.find((item) => item.externalId === event.target.value);
                        if (!candidate) { closeCandidate(); return; }
                        const existing = status?.repositories.find((repository) =>
                          repository.instanceId === connection.instanceId && repository.externalId === candidate.externalId,
                        );
                        candidateSelectRef.current = event.currentTarget;
                        candidateGeneration.current += 1;
                        setOpenCandidate({ connectionId: connection.id, candidate,
                          expectedRevision: existing?.configurationRevision ?? null });
                        setWorkflows([]);
                        setWorkflowDiagnostics([]);
                        setWorkflowChoice("");
                        setMapping(Object.fromEntries(
                          existing?.workflowMappings.map((item) => [item.externalValue, item.taskStatus]) ?? [],
                        ));
                        setProjectChoice(existing?.projectId ?? "");
                        setNewProjectName("");
                      }}
                    >
                      <option value="">{issueCopy.chooseRepository}</option>
                      {candidates.filter((candidate) => candidate.path.split("/")[0] === owners[connection.id]).map((candidate) => (
                        <option value={candidate.externalId} key={candidate.externalId}>
                          {candidate.path.split("/").slice(1).join("/")}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}
              {hasDiscovery && candidates.length === 0 && (
                <p className="integration-empty">{issueCopy.noRepositoriesDiscovered}</p>
              )}
              {openCandidate?.connectionId === connection.id && (
                <section
                  className="issue-config-panel"
                  aria-labelledby={`issue-${connection.provider}-config-title`}
                  aria-label={`${issueCopy.reconfigure}: ${openCandidate.candidate.path}`}
                >
                  <div className="issue-config-heading">
                    <h4 id={`issue-${connection.provider}-config-title`}>{openCandidate.candidate.path}</h4>
                    <button className="integration-button" type="button" onClick={closeCandidate}>
                      {issueCopy.closeConfiguration}
                    </button>
                  </div>
                  <button
                    className="integration-button"
                    type="button"
                    disabled={busy !== null}
                    onClick={() => void discoverWorkflow(connection.id, openCandidate.candidate)}
                  >
                    {issueCopy.discoverWorkflows}
                  </button>
                  {workflowDiagnostics.length > 0 && (
                    <p className="integration-alert warning">
                      {issueCopy.diagnostics}: {workflowDiagnostics.map(issueErrorMessage).join(", ")}
                    </p>
                  )}
                  {(() => {
                    const currentRepository = status?.repositories.find(
                      (repository) => repository.instanceId === connection.instanceId &&
                        repository.externalId === openCandidate.candidate.externalId,
                    );
                    return currentRepository &&
                      openCandidate.expectedRevision !== currentRepository.configurationRevision ? (
                      <div className="integration-alert warning" role="alert">
                        {issueErrorMessage("configuration_conflict")}
                        <button
                          className="integration-button"
                          type="button"
                          disabled={busy !== null}
                          onClick={() => void reloadRepositoryConfiguration()}
                        >
                          {issueCopy.reloadConfiguration}
                        </button>
                      </div>
                    ) : null;
                  })()}
                  <label>
                    {issueCopy.project}
                    <select
                      value={projectChoice}
                      disabled={busy !== null}
                      onChange={(event) => {
                        setProjectChoice(event.target.value);
                        if (event.target.value) setNewProjectName("");
                      }}
                    >
                      <option value="">{issueCopy.chooseProject}</option>
                      {(status?.projects ?? []).map((project) => (
                        <option value={project.id} key={project.id}>{project.name}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {issueCopy.newProject}
                    <input
                      value={newProjectName}
                      disabled={busy !== null}
                      onChange={(event) => {
                        setNewProjectName(event.target.value);
                        if (event.target.value) setProjectChoice("");
                      }}
                    />
                  </label>
                  <label>
                    {issueCopy.workflows}
                    <select
                      value={workflowChoice}
                      disabled={busy !== null}
                      onChange={(event) => {
                        setWorkflowChoice(event.target.value);
                        setMapping({});
                      }}
                    >
                      <option value="">{issueCopy.noWorkflow}</option>
                      {workflows.map((workflow, index) => (
                        <option value={String(index)} key={`${workflow.kind}:${workflow.externalId}`}>
                          {workflow.label} · {workflow.scope}
                        </option>
                      ))}
                    </select>
                  </label>
                  {workflowChoice !== "" && workflows[Number(workflowChoice)]?.values.map((value) => (
                    <label key={value.externalValue}>
                      {issueCopy.mapStatus}: {value.label}
                      <select
                        value={mapping[value.externalValue] ?? ""}
                        disabled={busy !== null}
                        onChange={(event) =>
                          setMapping((current) => ({ ...current, [value.externalValue]: event.target.value }))
                        }
                      >
                        <option value="">{issueCopy.unmapped}</option>
                        {(status?.workflowMappingsAvailable ?? []).map((taskStatus) => (
                          <option value={taskStatus} key={taskStatus}>{issueTaskStatuses[taskStatus] ?? taskStatus}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                  <button
                    className="integration-button primary"
                    type="button"
                    disabled={busy !== null || (!projectChoice && !newProjectName.trim())}
                    onClick={() => void saveRepository()}
                  >
                    {busy?.startsWith("configure:") ? issueCopy.saving : issueCopy.saveConfiguration}
                  </button>
                </section>
              )}
            </article>
          );
        })}
      </div>
      {status && providerRepositories.length > 0 && (
        <div className="issue-repository-list issue-shared-repositories">
          <h3>{issueCopy.repositories}</h3>
          {[true, false].map((selected) => {
            const repositories = [...new Map(providerRepositories.map((repository) => [
              `${repository.instanceId}:${repository.externalId}`, repository,
            ] as const)).values()].filter((repository) => providerRepositories.some((item) =>
              item.instanceId === repository.instanceId && item.externalId === repository.externalId && item.selected,
            ) === selected);
            const rows = repositories.map((repository) => {
            const coverage = providerRepositories.filter(
              (item) => item.instanceId === repository.instanceId &&
                item.externalId === repository.externalId,
            );
            const instance = status.instances.find((item) => item.id === repository.instanceId);
            return (
              <article className="issue-shared-repository" key={`${repository.instanceId}:${repository.externalId}`}>
                <div className="integration-card-heading">
                  <div>
                    <h4>{repository.path}</h4>
                    <p>
                      {repository.provider === "github" ? issueCopy.github : issueCopy.gitlab}
                      {" · "}{instance?.baseUrl ?? "—"}
                    </p>
                  </div>
                </div>
                <p>
                  {issueCopy.project}: {repository.projectName ?? issueCopy.chooseProject} ·{" "}
                  {issueCopy.workflows}: {repository.workflowKind
                    ? issueWorkflowKinds[repository.workflowKind] ?? repository.workflowKind
                    : issueCopy.workflowNone}
                </p>
                {repository.workflowMappings.length > 0
                  ? repository.workflowMappings.map((item) => (
                    <span className="integration-credential" key={item.externalValue}>
                      {item.externalValue} → {issueTaskStatuses[item.taskStatus] ?? item.taskStatus}
                    </span>
                  ))
                  : <p className="muted">{issueCopy.workflowNotReady}</p>}
                <div className="issue-coverage-list">
                  {coverage.map((source) => {
                    const connection = status.connections.find((item) => item.id === source.connectionId);
                    const state = source.state;
                    const issueStale = issueScopeIsStale(state, "issue");
                    const workflowStale = issueScopeIsStale(state, "workflow");
                    const issueElapsed = formatIssueElapsed(state?.issue_last_success_at);
                    const workflowElapsed = formatIssueElapsed(state?.workflow_last_success_at);
                    const issueError = errorText(state?.issue_error_code);
                    const workflowError = errorText(state?.workflow_error_code);
                    const connectionCanRead = connection?.authState === "connected" &&
                      connection.enabled && connection.identityActive && connection.credentialState === "stored";
                    return (
                      <div className="issue-coverage" key={source.connectionId}>
                        <div className="issue-coverage-header">
                          <strong>{connection?.displayName ?? issueCopy.accountUnavailable}</strong>
                          <span className={`integration-status ${source.selected ? "good" : "warn"}`}>
                            {source.selected ? issueCopy.selected : issueCopy.notSelected}
                          </span>
                        </div>
                        <p>{issueCopy.identityId}: {connection?.externalIdentity ?? issueCopy.notRecorded}</p>
                        <p role="status">{issueCopy.sourceReadiness[repositoryBriefReadiness(source)]}</p>
                        <p>
                          {issueCopy.state}: {phaseLabel(state?.issue_phase)} / {phaseLabel(state?.workflow_phase)}
                          {issueStale ? ` · ${issueCopy.issueStale}` : ""}
                          {workflowStale ? ` · ${issueCopy.workflowStale}` : ""}
                        </p>
                        {issueError ? <p className="integration-inline-error">{issueError}</p> : null}
                        {workflowError ? <p className="integration-inline-error">{workflowError}</p> : null}
                        <p>
                          {issueCopy.issueAttempt}: {formatIssueTimestamp(state?.issue_last_attempt_at) ?? issueCopy.notRecorded}
                          {" · "}{issueCopy.issueSuccess}: {formatIssueTimestamp(state?.issue_last_success_at) ?? issueCopy.notRecorded}
                          {issueElapsed ? ` (${issueElapsed})` : ""}
                        </p>
                        <p>
                          {issueCopy.workflowAttempt}: {formatIssueTimestamp(state?.workflow_last_attempt_at) ?? issueCopy.notRecorded}
                          {" · "}{issueCopy.workflowSuccess}: {formatIssueTimestamp(state?.workflow_last_success_at) ?? issueCopy.notRecorded}
                          {workflowElapsed ? ` (${workflowElapsed})` : ""}
                        </p>
                        {formatIssueTimestamp(state?.retry_after_at) && (
                          <p>{issueCopy.retryAfter}: {formatIssueTimestamp(state?.retry_after_at)}</p>
                        )}
                        <button
                          className="integration-button"
                          type="button"
                          aria-label={`${source.selected ? issueCopy.deselectRepository : issueCopy.selectRepository}: ${repository.path} · ${connection?.displayName ?? ""}`}
                          disabled={busy !== null || !connectionCanRead}
                          onClick={() => void setRepositorySelected(source, !source.selected)}
                        >
                          {source.selected ? issueCopy.deselectRepository : issueCopy.selectRepository}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </article>
            );
            });
            return selected ? rows : repositories.length > 0 && (
              <details key="disabled"><summary>{issueCopy.disabledRepositories}</summary>{rows}</details>
            );
          })}
        </div>
      )}
      {status && providerConnections.length === 0 && <p className="integration-empty">{providerCopy.empty}</p>}
            </section>
          );
        })}
      </div>
    </div>
  );
}
