import { useCallback, useEffect, useState } from "react";
import { copy } from "./copy";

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
    return <div className="integration-message" role="status">{copy.integrations.loading}</div>;
  }
  if (state.kind === "error") {
    return (
      <section className="integration-page" aria-labelledby="integrations-title">
        <div className="page-heading">
          <div>
            <div className="eyebrow">{copy.integrations.eyebrow}</div>
            <h1 id="integrations-title">{copy.integrations.title}</h1>
            <p>{copy.integrations.intro}</p>
          </div>
        </div>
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
      <div className="page-heading">
        <div>
          <div className="eyebrow">{copy.integrations.eyebrow}</div>
          <h1 id="integrations-title">{copy.integrations.title}</h1>
          <p>{copy.integrations.intro}</p>
        </div>
      </div>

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
      <HostInstructions resetOnly showKey={false} />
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
      {showClient && <code>{copy.integrations.composeCommand}</code>}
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
