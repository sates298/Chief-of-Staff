from __future__ import annotations

import json
import os
import sqlite3
import stat
import unicodedata
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Sequence
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import ValidationError
from app.domain.calendar_decisions import (
    CalendarRelevanceDecision,
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    DecisionScope,
    RelevanceChoice,
)
from app.domain.issues import (
    IssueAssignee,
    IssueConnection,
    IssueCoverage,
    IssueFact,
    IssueObservation,
    IssueProvenance,
    IssueRepository,
    IssueRepositoryBatch,
    IssueRepositoryState,
    IssueReconciliationCursor,
    ProviderInstance,
    IssueWorkflowMapping,
    issue_assignment_eligible,
    issue_link_is_safe,
)
from app.domain.accounts import GoogleAuthorization, SourceAccount

from app.domain.calendars import (
    AllDaySpan,
    Calendar,
    CalendarEvent,
    EventSpan,
    TimedSpan,
)
from app.domain.common import (
    Availability,
    CoverageWindow,
    DateValue,
    DomainSnapshot,
    InstantValue,
    SourcePhase,
    SourceRef,
    SourceState,
    TemporalValue,
    entity_id,
)
from app.domain.emails import EmailAddress, EmailMessage
from app.domain.projects import Project
from app.domain.tasknotes import TaskNotesConfiguration, tasknotes_v1_mappings
from app.domain.tasks import FloatingDeadline, Task, TaskDeadline, TaskPriority, TaskProjectMapping, TaskStatus
from app.domain.task_workspace import TaskWorkspace, WorkWindow, WorkspaceSource, WorkspaceTask

ISSUE_FRESHNESS_SECONDS = 300


TASK_FRESHNESS_SECONDS = 60


def _tasknotes_selection(configuration: TaskNotesConfiguration) -> dict[str, object]:
    mappings = configuration.mappings
    recognition: dict[str, object] = {"method": mappings.task_detection_method}
    if mappings.task_detection_method == "tag":
        recognition.update(
            {"tag": mappings.task_tag, "tags_property": mappings.tags_property}
        )
    elif mappings.task_detection_method == "property":
        recognition.update(
            {
                "marker_property": mappings.task_marker_property,
                "marker_value": mappings.task_marker_value,
            }
        )
    return {
        "source_key": configuration.source_key,
        "task_root": configuration.task_root,
        "archive_relative_path": configuration.archive_relative_path,
        "excluded_relative_paths": sorted(configuration.excluded_relative_paths),
        "recognition": recognition,
    }


def _tasknotes_scope_id(configuration: TaskNotesConfiguration) -> str:
    selection = json.dumps(
        _tasknotes_selection(configuration),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return str(uuid5(NAMESPACE_URL, f"tasknotes-scope:{selection}"))


_MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            display_color TEXT
        )""",
        """CREATE TABLE source_states (
            connection_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            capability TEXT NOT NULL CHECK (capability IN ('tasks', 'calendars', 'emails')),
            scope TEXT NOT NULL,
            phase TEXT NOT NULL CHECK (phase IN ('pending', 'ready', 'error', 'disabled')),
            last_attempt_at TEXT,
            last_success_at TEXT,
            window_start_kind TEXT CHECK (window_start_kind IN ('date', 'instant')),
            window_start_value TEXT,
            window_end_kind TEXT CHECK (window_end_kind IN ('date', 'instant')),
            window_end_value TEXT,
            stale INTEGER NOT NULL CHECK (stale IN (0, 1)),
            error_code TEXT,
            PRIMARY KEY (connection_id, capability, scope)
        )""",
        """CREATE TABLE task_records (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'task'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            source_status TEXT,
            deadline_kind TEXT CHECK (deadline_kind IN ('date', 'instant')),
            deadline_value TEXT,
            planned_for TEXT,
            opportunity_for TEXT,
            project_id TEXT REFERENCES projects(id),
            source_collection_ref TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE calendars (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'calendar'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            name TEXT NOT NULL,
            timezone TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE calendar_events (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'calendar_event'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            calendar_id TEXT NOT NULL REFERENCES calendars(id),
            title TEXT,
            span_kind TEXT NOT NULL CHECK (span_kind IN ('timed', 'all_day')),
            start_at TEXT,
            end_at TEXT,
            source_timezone TEXT,
            start_date TEXT,
            end_date_exclusive TEXT,
            status TEXT NOT NULL,
            busy INTEGER CHECK (busy IN (0, 1)),
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE email_messages (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'email'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            subject TEXT,
            sender_address TEXT,
            sender_display_name TEXT,
            received_at TEXT,
            preview TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE email_recipients (
            message_id TEXT NOT NULL REFERENCES email_messages(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            address TEXT NOT NULL,
            display_name TEXT,
            PRIMARY KEY (message_id, position)
        )""",
    ),
    (
        """CREATE TABLE source_accounts (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider = 'google'),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (provider, external_identity)
        )""",
        """CREATE TABLE google_authorizations (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts(id),
            credential_ref TEXT,
            status TEXT NOT NULL CHECK (status IN (
                'staging', 'connected', 'disconnected', 'disconnecting',
                'local_delete_failed', 'reconnect_required', 'policy_blocked'
            )),
            granted_scopes_json TEXT NOT NULL,
            last_error_code TEXT,
            revocation_unconfirmed INTEGER NOT NULL CHECK (revocation_unconfirmed IN (0, 1)),
            UNIQUE (account_id)
        )""",
    ),
    (
        """ALTER TABLE task_records ADD COLUMN blocked INTEGER NOT NULL
           DEFAULT 0 CHECK (blocked IN (0, 1))""",
        """ALTER TABLE task_records ADD COLUMN priority TEXT
           CHECK (priority IN ('low', 'normal', 'high'))""",
        "ALTER TABLE task_records ADD COLUMN source_priority TEXT",
        "ALTER TABLE task_records ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE task_records ADD COLUMN source_created_at TEXT",
        "ALTER TABLE task_records ADD COLUMN source_location TEXT",
        """CREATE TABLE task_bodies (
            task_id TEXT PRIMARY KEY REFERENCES task_records(id) ON DELETE CASCADE,
            description TEXT NOT NULL
        )""",
        """CREATE TABLE task_project_mappings (
            account_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            external_ref TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(id),
            PRIMARY KEY (account_id, namespace, external_ref)
        )""",
        """CREATE TABLE tasknotes_configuration (
            singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
            configuration_json TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE source_accounts_expanded (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider IN ('google', 'tasknotes')),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (provider, external_identity)
        )""",
        """INSERT INTO source_accounts_expanded
           SELECT id, provider, external_identity, display_name, created_at
           FROM source_accounts""",
        """CREATE TABLE google_authorizations_expanded (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts_expanded(id),
            credential_ref TEXT,
            status TEXT NOT NULL CHECK (status IN (
                'staging', 'connected', 'disconnected', 'disconnecting',
                'local_delete_failed', 'reconnect_required', 'policy_blocked'
            )),
            granted_scopes_json TEXT NOT NULL,
            last_error_code TEXT,
            revocation_unconfirmed INTEGER NOT NULL CHECK (revocation_unconfirmed IN (0, 1)),
            UNIQUE (account_id)
        )""",
        """INSERT INTO google_authorizations_expanded
           SELECT id, account_id, credential_ref, status, granted_scopes_json,
                  last_error_code, revocation_unconfirmed
           FROM google_authorizations""",
        "DROP TABLE google_authorizations",
        "DROP TABLE source_accounts",
        "ALTER TABLE source_accounts_expanded RENAME TO source_accounts",
        "ALTER TABLE google_authorizations_expanded RENAME TO google_authorizations",
    ),
    (
        "ALTER TABLE calendar_events ADD COLUMN description TEXT",
        "ALTER TABLE calendar_events ADD COLUMN location TEXT",
        "ALTER TABLE calendar_events ADD COLUMN join_url TEXT",
        "ALTER TABLE calendar_events ADD COLUMN participation TEXT",
        "ALTER TABLE calendar_events ADD COLUMN series_id TEXT",
        "ALTER TABLE calendar_events ADD COLUMN original_start_kind TEXT",
        "ALTER TABLE calendar_events ADD COLUMN original_start_value TEXT",
        "ALTER TABLE calendar_events ADD COLUMN equivalence_key TEXT",
        """CREATE TABLE calendar_discovery (
            account_id TEXT NOT NULL REFERENCES source_accounts(id) ON DELETE CASCADE,
            calendar_external_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            name TEXT NOT NULL,
            timezone TEXT,
            access_role TEXT,
            discovered_at TEXT NOT NULL,
            PRIMARY KEY (account_id, calendar_external_id),
            UNIQUE (calendar_id)
        )""",
        """CREATE TABLE calendar_selections (
            account_id TEXT NOT NULL,
            calendar_external_id TEXT NOT NULL,
            selected INTEGER NOT NULL CHECK (selected IN (0, 1)),
            participating INTEGER NOT NULL CHECK (participating IN (0, 1)),
            PRIMARY KEY (account_id, calendar_external_id),
            FOREIGN KEY (account_id, calendar_external_id)
                REFERENCES calendar_discovery(account_id, calendar_external_id)
                ON DELETE CASCADE
        )""",
        """CREATE TABLE calendar_sync_generation (
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            generation INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (account_id, calendar_id)
        )""",
        """CREATE TABLE calendar_tombstones (
            event_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            source_external_id TEXT NOT NULL,
            series_id TEXT,
            original_start_kind TEXT,
            original_start_value TEXT,
            observed_at TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_event_observations (
            event_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            span_kind TEXT NOT NULL CHECK (span_kind IN ('timed', 'all_day')),
            start_at TEXT,
            end_at TEXT,
            start_date TEXT,
            end_date_exclusive TEXT,
            status TEXT NOT NULL,
            observed_at TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_preferences (
            identity TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('occurrence', 'series')),
            relevance TEXT NOT NULL CHECK (relevance IN ('relevant', 'irrelevant')),
            PRIMARY KEY (identity, scope)
        )""",
        """CREATE TABLE calendar_relationship_decisions (
            left_identity TEXT NOT NULL,
            right_identity TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('occurrence', 'series')),
            kind TEXT NOT NULL CHECK (kind IN ('equivalent', 'reserves', 'separate')),
            accepted INTEGER NOT NULL CHECK (accepted IN (0, 1)),
            PRIMARY KEY (left_identity, right_identity, scope, kind)
        )""",
        """CREATE TABLE calendar_rule_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            busy_rule_enabled INTEGER NOT NULL CHECK (busy_rule_enabled IN (0, 1)),
            busy_markers_json TEXT NOT NULL,
            calendar_scope_json TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_decision_sources (
            identity TEXT NOT NULL,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            PRIMARY KEY (identity, account_id, calendar_id)
        )""",
        """CREATE TABLE calendar_relationship_observations (
            block_event_id TEXT NOT NULL,
            event_event_id TEXT NOT NULL,
            block_account_id TEXT NOT NULL,
            block_calendar_id TEXT NOT NULL,
            event_account_id TEXT NOT NULL,
            event_calendar_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            PRIMARY KEY (block_event_id, event_event_id)
        )""",
        "CREATE INDEX calendar_relationship_observation_time ON calendar_relationship_observations(observed_at)",
    ),
    (
        """CREATE TABLE tasknotes_sources (
            integration_id TEXT PRIMARY KEY,
            configuration_json TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision >= 1),
            preset_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE tasknotes_legacy_configurations (
            quarantine_id INTEGER PRIMARY KEY,
            configuration_json TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            reason TEXT NOT NULL
        )""",
        """INSERT INTO tasknotes_legacy_configurations
            (configuration_json, scope_id, updated_at, reason)
        SELECT configuration_json, scope_id, updated_at,
               CASE
                   WHEN json_valid(configuration_json) = 0 THEN 'malformed_json'
                   WHEN json_type(configuration_json, '$') <> 'object' THEN 'not_object'
                   WHEN COALESCE(json_type(configuration_json, '$.source_key'), '') <> 'text'
                       THEN 'missing_source_key'
                   WHEN trim(COALESCE(json_extract(configuration_json, '$.source_key'), '')) = ''
                       THEN 'empty_source_key'
                   ELSE 'incomplete_configuration'
               END
        FROM tasknotes_configuration
        WHERE CASE
            WHEN json_valid(configuration_json) = 0 THEN 0
            ELSE json_type(configuration_json, '$') = 'object'
                 AND COALESCE(json_type(configuration_json, '$.source_key'), '') = 'text'
                 AND length(trim(COALESCE(json_extract(configuration_json, '$.source_key'), ''))) > 0
                 AND COALESCE(json_type(configuration_json, '$.task_root'), '') = 'text'
                 AND COALESCE(json_type(configuration_json, '$.mappings'), '') = 'object'
        END = 0""",
        """UPDATE source_states
        SET phase = CASE WHEN phase = 'disabled' THEN 'disabled' ELSE 'error' END,
            stale = 1,
            error_code = CASE WHEN phase = 'disabled' THEN error_code
                              ELSE 'tasknotes_legacy_configuration_quarantined' END
        WHERE capability = 'tasks'
          AND scope IN (SELECT scope_id FROM tasknotes_legacy_configurations)""",
        """INSERT INTO tasknotes_sources (
            integration_id, configuration_json, scope_id, revision,
            preset_version, created_at, updated_at
        )
        SELECT json_extract(configuration_json, '$.source_key'), configuration_json,
               scope_id, 1, 'legacy', updated_at, updated_at
        FROM tasknotes_configuration
        WHERE CASE
            WHEN json_valid(configuration_json) = 0 THEN 0
            ELSE json_type(configuration_json, '$') = 'object'
                 AND COALESCE(json_type(configuration_json, '$.source_key'), '') = 'text'
                 AND length(trim(COALESCE(json_extract(configuration_json, '$.source_key'), ''))) > 0
                 AND COALESCE(json_type(configuration_json, '$.task_root'), '') = 'text'
                 AND COALESCE(json_type(configuration_json, '$.mappings'), '') = 'object'
        END = 1""",
        """CREATE TABLE tasknotes_scope_namespaces (
            integration_id TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            PRIMARY KEY (integration_id, scope_id)
        )""",
        """INSERT INTO tasknotes_scope_namespaces (integration_id, scope_id, namespace)
        SELECT json_extract(configuration_json, '$.source_key'), scope_id, 'tasknotes'
        FROM tasknotes_configuration
        WHERE CASE
            WHEN json_valid(configuration_json) = 0 THEN 0
            ELSE json_type(configuration_json, '$') = 'object'
                 AND COALESCE(json_type(configuration_json, '$.source_key'), '') = 'text'
                 AND length(trim(COALESCE(json_extract(configuration_json, '$.source_key'), ''))) > 0
                 AND COALESCE(json_type(configuration_json, '$.task_root'), '') = 'text'
                 AND COALESCE(json_type(configuration_json, '$.mappings'), '') = 'object'
        END = 1""",
        "DROP TABLE tasknotes_configuration",
        "CREATE INDEX tasknotes_sources_updated ON tasknotes_sources(updated_at)",
    ),
    (
        """CREATE TABLE IF NOT EXISTS tasknotes_legacy_configurations (
            quarantine_id INTEGER PRIMARY KEY,
            configuration_json TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            reason TEXT NOT NULL
        )""",
        """INSERT INTO tasknotes_legacy_configurations
            (configuration_json, scope_id, updated_at, reason)
        SELECT legacy.configuration_json, legacy.scope_id, legacy.updated_at,
               'legacy_identity_conflict_or_invalid'
        FROM tasknotes_sources AS legacy
        WHERE legacy.integration_id = 'legacy-tasknotes'
          AND CASE
              WHEN json_valid(legacy.configuration_json) = 0 THEN 0
              ELSE json_type(legacy.configuration_json, '$') = 'object'
                   AND COALESCE(json_type(legacy.configuration_json, '$.source_key'), '') = 'text'
                   AND length(trim(COALESCE(json_extract(legacy.configuration_json, '$.source_key'), ''))) > 0
                   AND COALESCE(json_type(legacy.configuration_json, '$.task_root'), '') = 'text'
                   AND COALESCE(json_type(legacy.configuration_json, '$.mappings'), '') = 'object'
                   AND NOT EXISTS (
                       SELECT 1 FROM tasknotes_sources AS other
                       WHERE other.integration_id =
                             json_extract(legacy.configuration_json, '$.source_key')
                         AND other.integration_id <> legacy.integration_id
                   )
                   AND NOT EXISTS (
                       SELECT 1 FROM tasknotes_scope_namespaces AS other_namespace
                       WHERE other_namespace.integration_id =
                             json_extract(legacy.configuration_json, '$.source_key')
                         AND other_namespace.scope_id = legacy.scope_id
                         AND other_namespace.integration_id <> legacy.integration_id
                   )
          END = 0""",
        """UPDATE source_states
        SET phase = CASE WHEN phase = 'disabled' THEN 'disabled' ELSE 'error' END,
            stale = 1,
            error_code = CASE WHEN phase = 'disabled' THEN error_code
                              ELSE 'tasknotes_legacy_configuration_quarantined' END
        WHERE capability = 'tasks'
          AND scope IN (
              SELECT legacy.scope_id
              FROM tasknotes_sources AS legacy
              JOIN tasknotes_legacy_configurations AS quarantined
                ON quarantined.scope_id = legacy.scope_id
               AND quarantined.configuration_json = legacy.configuration_json
              WHERE legacy.integration_id = 'legacy-tasknotes'
          )""",
        """DELETE FROM tasknotes_scope_namespaces
        WHERE integration_id = 'legacy-tasknotes'
          AND EXISTS (
              SELECT 1 FROM tasknotes_sources AS legacy
              WHERE legacy.integration_id = 'legacy-tasknotes'
                AND CASE
                    WHEN json_valid(legacy.configuration_json) = 0 THEN 0
                    ELSE json_type(legacy.configuration_json, '$') = 'object'
                         AND COALESCE(json_type(legacy.configuration_json, '$.source_key'), '') = 'text'
                         AND length(trim(COALESCE(json_extract(legacy.configuration_json, '$.source_key'), ''))) > 0
                         AND COALESCE(json_type(legacy.configuration_json, '$.task_root'), '') = 'text'
                         AND COALESCE(json_type(legacy.configuration_json, '$.mappings'), '') = 'object'
                         AND NOT EXISTS (
                             SELECT 1 FROM tasknotes_sources AS other
                             WHERE other.integration_id =
                                   json_extract(legacy.configuration_json, '$.source_key')
                               AND other.integration_id <> legacy.integration_id
                         )
                         AND NOT EXISTS (
                             SELECT 1 FROM tasknotes_scope_namespaces AS other_namespace
                             WHERE other_namespace.integration_id =
                                   json_extract(legacy.configuration_json, '$.source_key')
                               AND other_namespace.scope_id = legacy.scope_id
                               AND other_namespace.integration_id <> legacy.integration_id
                         )
                END = 0
          )""",
        """DELETE FROM tasknotes_sources
        WHERE integration_id = 'legacy-tasknotes'
          AND CASE
              WHEN json_valid(configuration_json) = 0 THEN 0
              ELSE json_type(configuration_json, '$') = 'object'
                   AND COALESCE(json_type(configuration_json, '$.source_key'), '') = 'text'
                   AND length(trim(COALESCE(json_extract(configuration_json, '$.source_key'), ''))) > 0
                   AND COALESCE(json_type(configuration_json, '$.task_root'), '') = 'text'
                   AND COALESCE(json_type(configuration_json, '$.mappings'), '') = 'object'
                   AND NOT EXISTS (
                       SELECT 1 FROM tasknotes_sources AS other
                       WHERE other.integration_id =
                             json_extract(tasknotes_sources.configuration_json, '$.source_key')
                         AND other.integration_id <> tasknotes_sources.integration_id
                   )
                   AND NOT EXISTS (
                       SELECT 1 FROM tasknotes_scope_namespaces AS other_namespace
                       WHERE other_namespace.integration_id =
                             json_extract(tasknotes_sources.configuration_json, '$.source_key')
                         AND other_namespace.scope_id = tasknotes_sources.scope_id
                         AND other_namespace.integration_id <> tasknotes_sources.integration_id
                   )
          END = 0""",
        """UPDATE tasknotes_scope_namespaces
        SET integration_id = (
            SELECT json_extract(configuration_json, '$.source_key')
            FROM tasknotes_sources WHERE integration_id = 'legacy-tasknotes'
        )
        WHERE integration_id = 'legacy-tasknotes'
          AND EXISTS (
              SELECT 1 FROM tasknotes_sources AS legacy
              WHERE legacy.integration_id = 'legacy-tasknotes'
                AND json_valid(legacy.configuration_json) = 1
                AND COALESCE(json_type(legacy.configuration_json, '$.source_key'), '') = 'text'
                AND length(trim(COALESCE(json_extract(legacy.configuration_json, '$.source_key'), ''))) > 0
          )""",
        """UPDATE tasknotes_sources
        SET integration_id = json_extract(configuration_json, '$.source_key')
        WHERE integration_id = 'legacy-tasknotes'
          AND json_valid(configuration_json) = 1
          AND COALESCE(json_type(configuration_json, '$.source_key'), '') = 'text'
          AND length(trim(COALESCE(json_extract(configuration_json, '$.source_key'), ''))) > 0""",
    ),
    (
        """CREATE TABLE provider_instances (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider IN ('github', 'gitlab')),
            base_url TEXT NOT NULL,
            api_root TEXT NOT NULL,
            web_root TEXT NOT NULL,
            verified_at TEXT,
            created_at TEXT NOT NULL,
            configuration_generation INTEGER NOT NULL DEFAULT 0 CHECK (configuration_generation >= 0),
            identity_generation INTEGER NOT NULL DEFAULT 0 CHECK (identity_generation >= 0),
            data_generation INTEGER NOT NULL DEFAULT 0 CHECK (data_generation >= 0),
            UNIQUE (provider, base_url)
        )""",
        """CREATE TABLE source_accounts_expanded (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider IN ('google', 'tasknotes', 'github', 'gitlab')),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            instance_id TEXT REFERENCES provider_instances(id),
            CHECK (
                (provider IN ('google', 'tasknotes') AND instance_id IS NULL)
                OR (provider IN ('github', 'gitlab') AND instance_id IS NOT NULL)
            )
        )""",
        """INSERT INTO source_accounts_expanded
           (id, provider, external_identity, display_name, created_at, instance_id)
           SELECT id, provider, external_identity, display_name, created_at, NULL
           FROM source_accounts""",
        """CREATE TABLE google_authorizations_expanded (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts_expanded(id),
            credential_ref TEXT,
            status TEXT NOT NULL CHECK (status IN (
                'staging', 'connected', 'disconnected', 'disconnecting',
                'local_delete_failed', 'reconnect_required', 'policy_blocked'
            )),
            granted_scopes_json TEXT NOT NULL,
            last_error_code TEXT,
            revocation_unconfirmed INTEGER NOT NULL CHECK (revocation_unconfirmed IN (0, 1)),
            UNIQUE (account_id)
        )""",
        """INSERT INTO google_authorizations_expanded
           SELECT id, account_id, credential_ref, status, granted_scopes_json,
                  last_error_code, revocation_unconfirmed
           FROM google_authorizations""",
        # Recreate Calendar's discovery/selection foreign keys against rebuilt accounts.
        """CREATE TABLE calendar_discovery_issue_upgrade AS
           SELECT * FROM calendar_discovery""",
        """CREATE TABLE calendar_selections_issue_upgrade AS
           SELECT * FROM calendar_selections""",
        "DROP TABLE calendar_selections",
        "DROP TABLE calendar_discovery",
        "DROP TABLE google_authorizations",
        "DROP TABLE source_accounts",
        "ALTER TABLE source_accounts_expanded RENAME TO source_accounts",
        "ALTER TABLE google_authorizations_expanded RENAME TO google_authorizations",
        """CREATE TABLE calendar_discovery (
            account_id TEXT NOT NULL REFERENCES source_accounts(id) ON DELETE CASCADE,
            calendar_external_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            name TEXT NOT NULL,
            timezone TEXT,
            access_role TEXT,
            discovered_at TEXT NOT NULL,
            PRIMARY KEY (account_id, calendar_external_id),
            UNIQUE (calendar_id)
        )""",
        """INSERT INTO calendar_discovery
           SELECT * FROM calendar_discovery_issue_upgrade""",
        """CREATE TABLE calendar_selections (
            account_id TEXT NOT NULL,
            calendar_external_id TEXT NOT NULL,
            selected INTEGER NOT NULL CHECK (selected IN (0, 1)),
            participating INTEGER NOT NULL CHECK (participating IN (0, 1)),
            PRIMARY KEY (account_id, calendar_external_id),
            FOREIGN KEY (account_id, calendar_external_id)
                REFERENCES calendar_discovery(account_id, calendar_external_id)
                ON DELETE CASCADE
        )""",
        """INSERT INTO calendar_selections
           SELECT * FROM calendar_selections_issue_upgrade""",
        "DROP TABLE calendar_discovery_issue_upgrade",
        "DROP TABLE calendar_selections_issue_upgrade",
        """CREATE UNIQUE INDEX source_accounts_global_identity
           ON source_accounts (provider, external_identity) WHERE instance_id IS NULL""",
        """CREATE UNIQUE INDEX source_accounts_instance_identity
           ON source_accounts (provider, instance_id, external_identity)
           WHERE instance_id IS NOT NULL""",
        """CREATE TABLE task_bodies_backup (
            task_id TEXT PRIMARY KEY,
            description TEXT NOT NULL
        )""",
        "INSERT INTO task_bodies_backup SELECT task_id, description FROM task_bodies",
        "DROP TABLE task_bodies",
        """CREATE TABLE task_records_expanded (
            id TEXT PRIMARY KEY,
            account_id TEXT,
            instance_id TEXT REFERENCES provider_instances(id),
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'task'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            source_status TEXT,
            deadline_kind TEXT CHECK (deadline_kind IN ('date', 'instant')),
            deadline_value TEXT,
            planned_for TEXT,
            opportunity_for TEXT,
            project_id TEXT REFERENCES projects(id),
            source_collection_ref TEXT,
            source_updated_at TEXT,
            blocked INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0, 1)),
            priority TEXT CHECK (priority IN ('low', 'normal', 'high')),
            source_priority TEXT,
            tags_json TEXT NOT NULL DEFAULT '[]',
            source_created_at TEXT,
            source_location TEXT,
            CHECK (
                (account_id IS NOT NULL AND instance_id IS NULL)
                OR (account_id IS NULL AND instance_id IS NOT NULL)
            ),
            UNIQUE (account_id, resource_kind, namespace, external_id),
            UNIQUE (instance_id, resource_kind, namespace, external_id)
        )""",
        """INSERT INTO task_records_expanded (
            id, account_id, instance_id, resource_kind, namespace, external_id,
            source_url, title, status, source_status, deadline_kind, deadline_value,
            planned_for, opportunity_for, project_id, source_collection_ref,
            source_updated_at, blocked, priority, source_priority, tags_json,
            source_created_at, source_location
        )
        SELECT id, account_id, NULL, resource_kind, namespace, external_id,
               source_url, title, status, source_status, deadline_kind, deadline_value,
               planned_for, opportunity_for, project_id, source_collection_ref,
               source_updated_at, blocked, priority, source_priority, tags_json,
               source_created_at, source_location
        FROM task_records""",
        "DROP TABLE task_records",
        "ALTER TABLE task_records_expanded RENAME TO task_records",
        """CREATE TABLE task_bodies (
            task_id TEXT PRIMARY KEY REFERENCES task_records(id) ON DELETE CASCADE,
            description TEXT NOT NULL
        )""",
        "INSERT INTO task_bodies SELECT task_id, description FROM task_bodies_backup",
        "DROP TABLE task_bodies_backup",
        """CREATE TABLE issue_connections (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts(id),
            auth_kind TEXT,
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
            identity_active INTEGER NOT NULL CHECK (identity_active IN (0, 1)),
            auth_state TEXT NOT NULL CHECK (auth_state IN (
                'pending', 'connected', 'expired', 'reconnect_required',
                'disconnected', 'policy_blocked'
            )),
            credential_ref TEXT,
            verified_permissions_json TEXT NOT NULL DEFAULT '[]',
            error_code TEXT,
            generation INTEGER NOT NULL DEFAULT 0 CHECK (generation >= 0)
        )""",
        """CREATE TABLE issue_repositories (
            id TEXT PRIMARY KEY,
            instance_id TEXT NOT NULL REFERENCES provider_instances(id),
            external_id TEXT NOT NULL,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            web_path TEXT NOT NULL,
            project_id TEXT REFERENCES projects(id),
            workflow_kind TEXT CHECK (workflow_kind IN (
                'github_project_v2', 'gitlab_board', 'gitlab_native'
            )),
            workflow_external_id TEXT,
            configuration_revision INTEGER NOT NULL DEFAULT 1 CHECK (configuration_revision > 0),
            CHECK ((workflow_kind IS NULL) = (workflow_external_id IS NULL)),
            UNIQUE (instance_id, external_id)
        )""",
        """CREATE TABLE issue_connection_repositories (
            connection_id TEXT NOT NULL REFERENCES issue_connections(id) ON DELETE CASCADE,
            repository_id TEXT NOT NULL REFERENCES issue_repositories(id) ON DELETE CASCADE,
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
            generation INTEGER NOT NULL DEFAULT 0 CHECK (generation >= 0),
            PRIMARY KEY (connection_id, repository_id)
        )""",
        """CREATE TABLE issue_workflow_mappings (
            repository_id TEXT NOT NULL REFERENCES issue_repositories(id) ON DELETE CASCADE,
            external_value TEXT NOT NULL,
            task_status TEXT NOT NULL CHECK (task_status IN (
                'backlog', 'todo', 'in_progress', 'done', 'canceled'
            )),
            PRIMARY KEY (repository_id, external_value)
        )""",
        """CREATE TABLE issue_repository_states (
            connection_id TEXT NOT NULL,
            repository_id TEXT NOT NULL,
            issue_phase TEXT NOT NULL CHECK (issue_phase IN ('pending', 'ready', 'error', 'disabled')),
            workflow_phase TEXT NOT NULL CHECK (workflow_phase IN ('pending', 'ready', 'error', 'disabled')),
            issue_last_attempt_at TEXT,
            issue_last_success_at TEXT,
            workflow_last_attempt_at TEXT,
            workflow_last_success_at TEXT,
            issues_complete INTEGER NOT NULL CHECK (issues_complete IN (0, 1)),
            workflow_complete INTEGER NOT NULL CHECK (workflow_complete IN (0, 1)),
            eligibility_complete INTEGER NOT NULL CHECK (eligibility_complete IN (0, 1)),
            issue_error_code TEXT,
            workflow_error_code TEXT,
            configuration_generation INTEGER NOT NULL,
            identity_generation INTEGER NOT NULL,
            data_generation INTEGER NOT NULL,
            selection_generation INTEGER NOT NULL,
            repository_revision INTEGER NOT NULL,
            PRIMARY KEY (connection_id, repository_id),
            FOREIGN KEY (connection_id, repository_id)
                REFERENCES issue_connection_repositories(connection_id, repository_id)
                ON DELETE CASCADE
        )""",
        """CREATE TABLE issue_facts (
            task_id TEXT PRIMARY KEY REFERENCES task_records(id) ON DELETE CASCADE,
            instance_id TEXT NOT NULL REFERENCES provider_instances(id),
            repository_id TEXT NOT NULL REFERENCES issue_repositories(id),
            external_issue_id TEXT NOT NULL,
            number TEXT NOT NULL,
            source_state TEXT NOT NULL CHECK (source_state IN ('open', 'closed')),
            workflow_value TEXT,
            workflow_status TEXT CHECK (workflow_status IN (
                'backlog', 'todo', 'in_progress', 'done', 'canceled'
            )),
            assignees_known INTEGER NOT NULL CHECK (assignees_known IN (0, 1)),
            deadline TEXT,
            source_created_at TEXT,
            source_updated_at TEXT,
            UNIQUE (instance_id, external_issue_id)
        )""",
        """CREATE TABLE issue_assignees (
            task_id TEXT NOT NULL REFERENCES issue_facts(task_id) ON DELETE CASCADE,
            external_id TEXT NOT NULL,
            login TEXT,
            display_name TEXT,
            PRIMARY KEY (task_id, external_id)
        )""",
        """CREATE TABLE issue_observations (
            task_id TEXT NOT NULL REFERENCES issue_facts(task_id) ON DELETE CASCADE,
            connection_id TEXT NOT NULL,
            repository_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            configuration_generation INTEGER NOT NULL,
            identity_generation INTEGER NOT NULL,
            data_generation INTEGER NOT NULL,
            connection_generation INTEGER NOT NULL,
            repository_revision INTEGER NOT NULL,
            selection_generation INTEGER NOT NULL,
            PRIMARY KEY (task_id, connection_id, repository_id),
            FOREIGN KEY (connection_id, repository_id)
                REFERENCES issue_connection_repositories(connection_id, repository_id)
                ON DELETE CASCADE
        )""",
    ),
    (
        """ALTER TABLE issue_repository_states
           ADD COLUMN connection_generation INTEGER
           CHECK (connection_generation IS NULL OR connection_generation >= 0)""",
    ),
    (
        """ALTER TABLE issue_connection_repositories
           ADD COLUMN attempt_generation INTEGER NOT NULL DEFAULT 0
           CHECK (attempt_generation >= 0)""",
    ),
    (
        """ALTER TABLE issue_repositories
           ADD COLUMN commit_generation INTEGER NOT NULL DEFAULT 0
           CHECK (commit_generation >= 0)""",
    ),
    (
        """ALTER TABLE provider_instances
           ADD COLUMN allow_private_network INTEGER NOT NULL DEFAULT 0
           CHECK (allow_private_network IN (0, 1))""",
        "ALTER TABLE provider_instances ADD COLUMN ca_bundle_name TEXT",
        "ALTER TABLE issue_connections ADD COLUMN workflow_credential_ref TEXT",
        "ALTER TABLE issue_repository_states ADD COLUMN retry_after_at TEXT",
    ),
    (
        """CREATE TABLE issue_credential_cleanup (
            id TEXT PRIMARY KEY,
            instance_id TEXT NOT NULL REFERENCES provider_instances(id),
            connection_id TEXT NOT NULL REFERENCES issue_connections(id),
            credential_kind TEXT NOT NULL CHECK (credential_kind IN (
                'gitlab', 'github_issues', 'github_projects'
            )),
            credential_ref TEXT NOT NULL,
            error_code TEXT NOT NULL DEFAULT 'local_delete_pending',
            UNIQUE (credential_kind, credential_ref)
        )""",
    ),
    (
        """CREATE TABLE issue_api_budgets (
            instance_id TEXT NOT NULL REFERENCES provider_instances(id),
            principal_id TEXT NOT NULL,
            retry_after_at TEXT NOT NULL,
            PRIMARY KEY (instance_id, principal_id)
        )""",
    ),
    (
        """CREATE TABLE task_work_windows (
            task_id TEXT PRIMARY KEY REFERENCES task_records(id) ON DELETE CASCADE,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL
        )""",
    ),
    (
        """CREATE TABLE source_accounts_reminders (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider IN ('google', 'tasknotes', 'github', 'gitlab', 'apple_reminders')),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            instance_id TEXT REFERENCES provider_instances(id),
            CHECK (
                (provider IN ('google', 'tasknotes', 'apple_reminders') AND instance_id IS NULL)
                OR (provider IN ('github', 'gitlab') AND instance_id IS NOT NULL)
            )
        )""",
        """INSERT INTO source_accounts_reminders
           SELECT id, provider, external_identity, display_name, created_at, instance_id
           FROM source_accounts""",
        "DROP TABLE source_accounts",
        "ALTER TABLE source_accounts_reminders RENAME TO source_accounts",
        """CREATE UNIQUE INDEX source_accounts_global_identity
           ON source_accounts (provider, external_identity) WHERE instance_id IS NULL""",
        """CREATE UNIQUE INDEX source_accounts_instance_identity
           ON source_accounts (provider, instance_id, external_identity)
           WHERE instance_id IS NOT NULL""",
        "ALTER TABLE task_records ADD COLUMN deadline_floating TEXT",
        "ALTER TABLE task_records ADD COLUMN deadline_source_timezone TEXT",
        """CREATE TABLE reminders_pairing (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            account_id TEXT NOT NULL REFERENCES source_accounts(id),
            token_digest TEXT NOT NULL,
            generation INTEGER NOT NULL CHECK (generation > 0)
        )""",
        """CREATE TABLE reminders_lists (
            list_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            discovered_at TEXT NOT NULL,
            selected INTEGER NOT NULL DEFAULT 0 CHECK (selected IN (0, 1)),
            generation INTEGER NOT NULL CHECK (generation > 0),
            last_order INTEGER NOT NULL DEFAULT 0 CHECK (last_order >= 0)
        )""",
    ),
)

TASKNOTES_SINGLETON_SCHEMA_VERSION = 4
TASKNOTES_MULTI_SOURCE_SCHEMA_VERSION = 5
TASK_WORK_WINDOWS_SCHEMA_VERSION = 14
APPLE_REMINDERS_SCHEMA_VERSION = 15
SCHEMA_VERSION = len(_MIGRATIONS)




@dataclass(frozen=True)
class SQLiteSnapshot:
    tasks: DomainSnapshot[Task]
    calendars: DomainSnapshot[Calendar]
    events: DomainSnapshot[CalendarEvent]
    emails: DomainSnapshot[EmailMessage]
    projects: tuple[Project, ...]
    issue_coverage: IssueCoverage
    active_task_project_ids: tuple[str, ...]
    calendar_rules: CalendarRuleSettings = field(default_factory=CalendarRuleSettings)
    calendar_selections: tuple[CalendarSourceSelection, ...] = ()
    calendar_preferences: tuple[CalendarRelevanceDecision, ...] = ()
    calendar_relationships: tuple[CalendarRelationshipDecision, ...] = ()
    calendar_tombstones: frozenset[str] = frozenset()
    calendar_relationship_observations: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class TaskDetailSnapshot:
    task: Task
    description: str | None
    project: Project | None
    source_states: tuple[SourceState, ...]
    stale: bool
    issue: IssueProvenance | None = None
    reminders_list_name: str | None = None



@dataclass(frozen=True)
class IssueSyncTarget:
    instance: ProviderInstance
    account: SourceAccount
    connection: IssueConnection
    repository: IssueRepository
    state: IssueRepositoryState | None


@dataclass(frozen=True)
class IssueCredentialCleanup:
    id: str
    instance_id: str
    connection_id: str
    credential_kind: str
    credential_ref: str
    error_code: str

@dataclass(frozen=True)
class StoredTaskNotesConfiguration:
    integration_id: str
    configuration: TaskNotesConfiguration
    scope_id: str
    namespace: str
    revision: int
    preset_version: str
    updated_at: datetime


class TaskNotesRevisionConflict(Exception):
    pass


class TaskNotesRootConflict(Exception):
    pass


class TaskNotesSourceLimitReached(Exception):
    pass


def _tasknotes_root_key(path: str) -> str:
    normalized = os.path.normcase(os.path.normpath(path))
    return unicodedata.normalize("NFC", normalized).casefold()


def _tasknotes_roots_overlap(left: str, right: str) -> bool:
    left_key, right_key = _tasknotes_root_key(left), _tasknotes_root_key(right)
    return (
        left_key == right_key
        or left_key.startswith(right_key.rstrip(os.sep) + os.sep)
        or right_key.startswith(left_key.rstrip(os.sep) + os.sep)
    )


def _validate_tasknotes_roots(
    connection: sqlite3.Connection,
    configuration: TaskNotesConfiguration,
    *,
    exclude_integration_id: str | None = None,
) -> None:
    if not configuration.enabled or configuration.task_root is None:
        return
    rows = connection.execute(
        "SELECT integration_id, configuration_json FROM tasknotes_sources"
    ).fetchall()
    for row in rows:
        if row["integration_id"] == exclude_integration_id:
            continue
        other = TaskNotesConfiguration.model_validate_json(row["configuration_json"])
        if other.enabled and other.task_root is not None and _tasknotes_roots_overlap(
            configuration.task_root, other.task_root
        ):
            raise TaskNotesRootConflict


def _tasknotes_namespace(
    connection: sqlite3.Connection, integration_id: str, scope_id: str
) -> str:
    row = connection.execute(
        """SELECT namespace FROM tasknotes_scope_namespaces
           WHERE integration_id = ? AND scope_id = ?""",
        (integration_id, scope_id),
    ).fetchone()
    if row is not None:
        return row["namespace"]
    namespace = f"tasknotes:{scope_id}"
    connection.execute(
        """INSERT INTO tasknotes_scope_namespaces (integration_id, scope_id, namespace)
           VALUES (?, ?, ?)""",
        (integration_id, scope_id, namespace),
    )
    return namespace


def _tasknotes_pending_state(
    configuration: TaskNotesConfiguration,
    scope_id: str,
    previous: SourceState | None,
    *,
    disabled: bool = False,
) -> SourceState:
    account_id = configuration.source_key or "tasknotes"
    return SourceState(
        connection_id=f"tasknotes:{account_id}",
        account_id=account_id,
        capability="tasks",
        scope=scope_id,
        phase=SourcePhase.DISABLED if disabled else SourcePhase.PENDING,
        last_attempt_at=previous.last_attempt_at if previous else None,
        last_success_at=previous.last_success_at if previous else None,
        stale=bool(previous and previous.last_success_at is not None),
    )


def _stored_tasknotes_configuration(
    connection: sqlite3.Connection, row: sqlite3.Row
) -> StoredTaskNotesConfiguration:
    configuration = TaskNotesConfiguration.model_validate_json(row["configuration_json"])
    preset_version = row["preset_version"]
    if preset_version == "legacy":
        expected = tasknotes_v1_mappings(
            configuration.mappings.source_timezone or "Europe/Warsaw"
        )
        preset_version = (
            "tasknotes-v1" if configuration.mappings == expected else "custom"
        )
        connection.execute(
            "UPDATE tasknotes_sources SET preset_version = ? WHERE integration_id = ?",
            (preset_version, row["integration_id"]),
        )
    return StoredTaskNotesConfiguration(
        integration_id=row["integration_id"],
        configuration=configuration,
        scope_id=row["scope_id"],
        namespace=_tasknotes_namespace(
            connection, row["integration_id"], row["scope_id"]
        ),
        revision=row["revision"],
        preset_version=preset_version,
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
def _timestamp(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _parse_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


def _temporal_columns(value: TemporalValue | None) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    raw_value = value.value.astimezone(UTC) if value.kind == "instant" else value.value
    return value.kind, raw_value.isoformat()


def _temporal_value(kind: str | None, value: str | None) -> TemporalValue | None:
    if kind is None and value is None:
        return None
    if kind is None or value is None:
        raise ValueError("stored temporal value is incomplete")
    if kind == "date":
        return DateValue(value=date.fromisoformat(value))
    if kind == "instant":
        return InstantValue(value=datetime.fromisoformat(value))
    raise ValueError("stored temporal value kind is invalid")

def _source_values(source: SourceRef) -> tuple[str, str, str, str, str | None]:
    if source.account_id is None:
        raise ValueError("this source table requires an account-owned source")
    return (
        source.account_id,
        source.resource_kind,
        source.namespace,
        source.external_id,
        source.source_url,
    )


def _task_source_values(source: SourceRef) -> tuple[str | None, str | None, str, str, str, str | None]:
    return (
        source.account_id,
        source.instance_id,
        source.resource_kind,
        source.namespace,
        source.external_id,
        source.source_url,
    )


def _source(row: sqlite3.Row) -> SourceRef:
    return SourceRef(
        account_id=row["account_id"],
        instance_id=row["instance_id"] if "instance_id" in row.keys() else None,
        resource_kind=row["resource_kind"],
        namespace=row["namespace"],
        external_id=row["external_id"],
        source_url=row["source_url"],
    )


def _state_window_columns(
    window: CoverageWindow | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    if window is None:
        return None, None, None, None
    start_kind, start_value = _temporal_columns(window.start)
    end_kind, end_value = _temporal_columns(window.end)
    return start_kind, start_value, end_kind, end_value


def _state_window(row: sqlite3.Row) -> CoverageWindow | None:
    start = _temporal_value(row["window_start_kind"], row["window_start_value"])
    end = _temporal_value(row["window_end_kind"], row["window_end_value"])
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise ValueError("stored source coverage window is incomplete")
    return CoverageWindow(start=start, end=end)


def _state(row: sqlite3.Row) -> SourceState:
    return SourceState(
        connection_id=row["connection_id"],
        account_id=row["account_id"],
        capability=row["capability"],
        scope=row["scope"],
        phase=row["phase"],
        last_attempt_at=_parse_datetime(row["last_attempt_at"]),
        last_success_at=_parse_datetime(row["last_success_at"]),
        covered_window=_state_window(row),
        stale=bool(row["stale"]),
        error_code=row["error_code"],
    )


def _task_state_freshness(
    state: SourceState, snapshot_at: datetime, provider: str | None = None
) -> SourceState:
    freshness = ISSUE_FRESHNESS_SECONDS if provider in ("github", "gitlab", "apple_reminders") or state.connection_id == "apple_reminders" else TASK_FRESHNESS_SECONDS
    if (
        state.connection_id == "apple_reminders"
        and state.phase == SourcePhase.PENDING
        and state.last_success_at is None
        and state.last_attempt_at is not None
        and snapshot_at - state.last_attempt_at >= timedelta(seconds=300)
    ):
        return state.model_copy(update={"phase": SourcePhase.ERROR, "error_code": "helper_unavailable"})
    if (
        state.last_success_at is not None
        and snapshot_at - state.last_success_at >= timedelta(seconds=freshness)
    ):
        return state.model_copy(update={"stale": True})
    return state


def _issue_projection_state(
    connection: sqlite3.Connection, snapshot_at: datetime
) -> tuple[list[SourceState], IssueCoverage]:
    rows = connection.execute(
        """SELECT c.id AS connection_id, c.account_id, c.auth_state,
                  c.generation AS connection_generation,
                  s.generation AS selection_generation, r.id AS repository_id,
                  r.configuration_revision, p.configuration_generation,
                  p.identity_generation, p.data_generation,
                  st.issue_phase, st.issue_last_attempt_at, st.issue_last_success_at,
                  st.issues_complete, st.workflow_phase, st.workflow_last_success_at,
                  st.workflow_complete, st.eligibility_complete,
                  st.issue_error_code, st.workflow_error_code,
                  st.configuration_generation AS state_configuration_generation,
                  st.identity_generation AS state_identity_generation,
                  st.data_generation AS state_data_generation,
                  st.connection_generation AS state_connection_generation,
                  st.selection_generation AS state_selection_generation,
                  st.repository_revision AS state_repository_revision,
                  EXISTS (
                      SELECT 1 FROM issue_facts f
                      JOIN issue_observations o ON o.task_id = f.task_id
                      WHERE f.repository_id = r.id AND f.source_state = 'open'
                        AND f.workflow_status IS NULL
                        AND o.connection_id = c.id AND o.repository_id = r.id
                  ) AS unknown_workflow
           FROM issue_connection_repositories s
           JOIN issue_connections c ON c.id = s.connection_id
           JOIN source_accounts a ON a.id = c.account_id
           JOIN provider_instances p ON p.id = a.instance_id
           JOIN issue_repositories r ON r.id = s.repository_id
           LEFT JOIN issue_repository_states st
             ON st.connection_id = c.id AND st.repository_id = r.id
           WHERE s.enabled = 1 AND c.identity_active = 1 AND p.verified_at IS NOT NULL
           ORDER BY c.id, r.id"""
    ).fetchall()
    states: list[SourceState] = []
    issue_complete = workflow_complete = eligibility_complete = True
    any_unknown_workflow = any_stale = False
    for row in rows:
        state_present = row["issue_phase"] is not None
        generations_current = state_present and (
            row["state_configuration_generation"] == row["configuration_generation"]
            and row["state_identity_generation"] == row["identity_generation"]
            and row["state_data_generation"] == row["data_generation"]
            and row["state_connection_generation"] == row["connection_generation"]
            and row["state_selection_generation"] == row["selection_generation"]
            and row["state_repository_revision"] == row["configuration_revision"]
        )
        issue_success = _parse_datetime(row["issue_last_success_at"])
        workflow_success = _parse_datetime(row["workflow_last_success_at"])
        issue_fresh = (
            issue_success is not None
            and snapshot_at - issue_success < timedelta(seconds=ISSUE_FRESHNESS_SECONDS)
        )
        workflow_fresh = (
            workflow_success is not None
            and snapshot_at - workflow_success < timedelta(seconds=ISSUE_FRESHNESS_SECONDS)
        )
        current_auth = row["auth_state"] == "connected"
        issue_ok = bool(row["issues_complete"]) and generations_current and issue_fresh and current_auth
        workflow_ok = (
            bool(row["workflow_complete"])
            and generations_current
            and workflow_fresh
            and current_auth
        )
        eligibility_ok = bool(row["eligibility_complete"]) and generations_current and current_auth
        stale = not issue_ok or not workflow_ok or not eligibility_ok
        phase = row["issue_phase"] if state_present else SourcePhase.PENDING.value
        error_code = row["issue_error_code"] if state_present else None
        if not current_auth:
            phase = SourcePhase.ERROR.value
            error_code = error_code or "authorization_required"
        states.append(
            SourceState(
                connection_id=row["connection_id"],
                account_id=row["account_id"],
                capability="tasks",
                scope=row["repository_id"],
                phase=phase,
                last_attempt_at=_parse_datetime(row["issue_last_attempt_at"]),
                last_success_at=issue_success,
                stale=stale,
                error_code=error_code,
            )
        )
        issue_complete = issue_complete and issue_ok
        workflow_complete = workflow_complete and workflow_ok
        eligibility_complete = eligibility_complete and eligibility_ok
        any_unknown_workflow = any_unknown_workflow or bool(row["unknown_workflow"])
        any_stale = any_stale or stale
    coverage = IssueCoverage(
        selected_scopes=len(rows),
        issues_complete=issue_complete,
        workflow_complete=workflow_complete,
        eligibility_complete=eligibility_complete,
        unknown_workflow=any_unknown_workflow,
        stale=any_stale,
    )
    return states, coverage


def _availability(states: Sequence[SourceState]) -> Availability:
    if not states:
        return Availability.NOT_CONFIGURED
    enabled = [state for state in states if state.phase != SourcePhase.DISABLED]
    if not enabled:
        return Availability.DISABLED
    usable = [state for state in enabled if state.phase == SourcePhase.READY]
    if usable and len(usable) == len(enabled) and not any(state.stale for state in enabled):
        return Availability.READY
    has_cached_snapshot = any(state.last_success_at is not None for state in enabled)
    if usable or has_cached_snapshot:
        return Availability.PARTIAL
    if any(state.phase == SourcePhase.ERROR for state in enabled):
        return Availability.UNAVAILABLE
    return Availability.PENDING


def _record_scope(record: Task | Calendar | CalendarEvent | EmailMessage) -> str:
    if isinstance(record, Task):
        return record.source_collection_ref or record.source.namespace
    if isinstance(record, CalendarEvent):
        return record.calendar_id
    if isinstance(record, Calendar):
        return record.id
    return record.source.namespace


def _active_scopes(states: Sequence[SourceState]) -> set[tuple[str, str]]:
    return {
        (state.account_id, state.scope)
        for state in states
        if state.phase != SourcePhase.DISABLED
    }


def _tasknotes_scope_is_current(
    connection: sqlite3.Connection,
    integration_id: str,
    account_id: str,
    scope: str,
    revision: int,
    namespace: str,
) -> bool:
    row = connection.execute(
        """SELECT configuration_json, scope_id, revision
           FROM tasknotes_sources WHERE integration_id = ?""",
        (integration_id,),
    ).fetchone()
    if (
        row is None
        or row["scope_id"] != scope
        or row["revision"] != revision
    ):
        return False
    configuration = TaskNotesConfiguration.model_validate_json(row["configuration_json"])
    if not configuration.enabled or configuration.source_key != account_id:
        return False
    namespace_row = connection.execute(
        """SELECT namespace FROM tasknotes_scope_namespaces
           WHERE integration_id = ? AND scope_id = ?""",
        (integration_id, scope),
    ).fetchone()
    return namespace_row is not None and namespace_row["namespace"] == namespace
def _validate_states(
    states: Sequence[SourceState],
    capability: str,
    required_scopes: set[tuple[str, str]],
) -> list[SourceState]:
    validated = [SourceState.model_validate(state) for state in states]
    if any(state.capability != capability for state in validated):
        raise ValueError(f"source state capability must be {capability!r}")
    available_scopes = {(state.account_id, state.scope) for state in validated}
    if not required_scopes.issubset(available_scopes):
        raise ValueError("each record requires a matching account and source scope")
    return validated




def _upsert_states(connection: sqlite3.Connection, states: Sequence[SourceState]) -> None:
    for state in states:
        start_kind, start_value, end_kind, end_value = _state_window_columns(
            state.covered_window
        )
        connection.execute(
            """INSERT INTO source_states (
                connection_id, account_id, capability, scope, phase,
                last_attempt_at, last_success_at, window_start_kind,
                window_start_value, window_end_kind, window_end_value,
                stale, error_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(connection_id, capability, scope) DO UPDATE SET
                account_id=excluded.account_id, phase=excluded.phase,
                last_attempt_at=excluded.last_attempt_at,
                last_success_at=excluded.last_success_at,
                window_start_kind=excluded.window_start_kind,
                window_start_value=excluded.window_start_value,
                window_end_kind=excluded.window_end_kind,
                window_end_value=excluded.window_end_value,
                stale=excluded.stale, error_code=excluded.error_code""",
            (
                state.connection_id,
                state.account_id,
                state.capability,
                state.scope,
                state.phase.value,
                _timestamp(state.last_attempt_at),
                _timestamp(state.last_success_at),
                start_kind,
                start_value,
                end_kind,
                end_value,
                int(state.stale),
                state.error_code,
            ),
        )


def _task_deadline_from_row(row: sqlite3.Row) -> TaskDeadline | None:
    if row["deadline_floating"] is not None:
        return FloatingDeadline(value=datetime.fromisoformat(row["deadline_floating"]))
    return _temporal_value(row["deadline_kind"], row["deadline_value"])


def _task_from_row(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        source=_source(row),
        title=row["title"],
        status=row["status"],
        source_status=row["source_status"],
        blocked=bool(row["blocked"]),
        priority=TaskPriority(row["priority"]) if row["priority"] is not None else None,
        source_priority=row["source_priority"],
        deadline=_task_deadline_from_row(row),
        deadline_source_timezone=row["deadline_source_timezone"],
        planned_for=_date(row["planned_for"]),
        opportunity_for=_date(row["opportunity_for"]),
        project_id=row["project_id"],
        source_collection_ref=row["source_collection_ref"],
        source_location=row["source_location"],
        tags=json.loads(row["tags_json"]),
        source_created_at=_parse_datetime(row["source_created_at"]),
        source_updated_at=_parse_datetime(row["source_updated_at"]),
    )


def _read_tasks(
    connection: sqlite3.Connection, *, account_owned_only: bool = False
) -> list[Task]:
    """Read complete canonical tasks, separate from the Daily Brief issue projection."""
    query = "SELECT * FROM task_records"
    if account_owned_only:
        query += " WHERE instance_id IS NULL"
    rows = connection.execute(query + " ORDER BY id").fetchall()
    return [_task_from_row(row) for row in rows]


def _read_brief_issue_tasks(connection: sqlite3.Connection) -> list[Task]:
    rows = connection.execute(
        """SELECT t.*
           FROM task_records t
           JOIN issue_facts f
             ON f.task_id = t.id AND f.instance_id = t.instance_id
           JOIN issue_repositories r
             ON r.id = f.repository_id AND r.instance_id = f.instance_id
           JOIN issue_workflow_mappings m
             ON m.repository_id = r.id
            AND m.external_value = f.workflow_value
            AND m.task_status = 'in_progress'
           WHERE t.namespace = 'issues'
             AND t.status = 'in_progress'
             AND f.source_state = 'open'
             AND f.workflow_status = 'in_progress'
             AND f.assignees_known = 1
             AND (
                 NOT EXISTS (
                     SELECT 1 FROM issue_assignees ia
                     WHERE ia.task_id = f.task_id
                 )
                 OR EXISTS (
                     SELECT 1
                     FROM issue_assignees ia
                     JOIN issue_connections identity
                       ON identity.identity_active = 1
                     JOIN source_accounts principal
                       ON principal.id = identity.account_id
                     WHERE ia.task_id = f.task_id
                       AND principal.instance_id = f.instance_id
                       AND principal.external_identity = ia.external_id
                 )
             )
             AND EXISTS (
                 SELECT 1
                 FROM issue_observations o
                 JOIN issue_connection_repositories s
                   ON s.connection_id = o.connection_id
                  AND s.repository_id = o.repository_id
                 JOIN issue_connections c ON c.id = o.connection_id
                 JOIN source_accounts account ON account.id = c.account_id
                 JOIN provider_instances instance ON instance.id = account.instance_id
                 JOIN issue_repository_states st
                   ON st.connection_id = o.connection_id
                  AND st.repository_id = o.repository_id
                 WHERE o.task_id = f.task_id
                   AND o.repository_id = f.repository_id
                   AND s.enabled = 1
                   AND c.identity_active = 1
                   AND account.instance_id = f.instance_id
                   AND instance.verified_at IS NOT NULL
                   AND o.selection_generation = s.generation
                   AND o.repository_revision = r.configuration_revision
                   AND st.repository_revision = r.configuration_revision
             )
           ORDER BY t.id"""
    ).fetchall()
    return [_task_from_row(row) for row in rows]


def _read_active_issue_project_ids(connection: sqlite3.Connection) -> tuple[str, ...]:
    rows = connection.execute(
        """SELECT DISTINCT r.project_id
           FROM task_records t
           JOIN issue_facts f
             ON f.task_id = t.id AND f.instance_id = t.instance_id
           JOIN issue_repositories r
             ON r.id = f.repository_id AND r.instance_id = f.instance_id
           LEFT JOIN issue_workflow_mappings m
             ON m.repository_id = r.id AND m.external_value = f.workflow_value
           WHERE t.namespace = 'issues'
             AND r.project_id IS NOT NULL
             AND f.source_state = 'open'
             AND f.assignees_known = 1
             AND COALESCE(m.task_status, f.workflow_status, t.status)
                 NOT IN ('done', 'canceled')
             AND (
                 NOT EXISTS (
                     SELECT 1 FROM issue_assignees ia
                     WHERE ia.task_id = f.task_id
                 )
                 OR EXISTS (
                     SELECT 1
                     FROM issue_assignees ia
                     JOIN issue_connections identity
                       ON identity.identity_active = 1
                     JOIN source_accounts principal
                       ON principal.id = identity.account_id
                     WHERE ia.task_id = f.task_id
                       AND principal.instance_id = f.instance_id
                       AND principal.external_identity = ia.external_id
                 )
             )
             AND EXISTS (
                 SELECT 1
                 FROM issue_observations o
                 JOIN issue_connection_repositories s
                   ON s.connection_id = o.connection_id
                  AND s.repository_id = o.repository_id
                 JOIN issue_connections c ON c.id = o.connection_id
                 JOIN source_accounts account ON account.id = c.account_id
                 JOIN provider_instances instance ON instance.id = account.instance_id
                 WHERE o.task_id = f.task_id
                   AND o.repository_id = f.repository_id
                   AND s.enabled = 1
                   AND c.identity_active = 1
                   AND account.instance_id = f.instance_id
                   AND instance.verified_at IS NOT NULL
             )
           ORDER BY r.project_id"""
    ).fetchall()
    return tuple(row["project_id"] for row in rows)



def _upsert_task(
    connection: sqlite3.Connection,
    task: Task,
    *,
    replace_body: bool,
) -> None:
    floating = task.deadline if isinstance(task.deadline, FloatingDeadline) else None
    deadline_kind, deadline_value = _temporal_columns(None if floating else task.deadline)
    owner_column = "instance_id" if task.source.instance_id is not None else "account_id"
    connection.execute(
        f"""INSERT INTO task_records (
            id, account_id, instance_id, resource_kind, namespace, external_id, source_url,
            title, status, source_status, deadline_kind, deadline_value,
            planned_for, opportunity_for, project_id, source_collection_ref,
            source_updated_at, blocked, priority, source_priority, tags_json,
            source_created_at, source_location, deadline_floating, deadline_source_timezone
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT({owner_column}, resource_kind, namespace, external_id)
        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
            title=excluded.title, status=excluded.status,
            source_status=excluded.source_status,
            deadline_kind=excluded.deadline_kind,
            deadline_value=excluded.deadline_value,
            planned_for=excluded.planned_for,
            opportunity_for=excluded.opportunity_for,
            project_id=excluded.project_id,
            source_collection_ref=excluded.source_collection_ref,
            source_updated_at=excluded.source_updated_at,
            blocked=excluded.blocked, priority=excluded.priority,
            source_priority=excluded.source_priority, tags_json=excluded.tags_json,
            source_created_at=excluded.source_created_at,
            source_location=excluded.source_location,
            deadline_floating=excluded.deadline_floating,
            deadline_source_timezone=excluded.deadline_source_timezone""",
        (
            task.id,
            *_task_source_values(task.source),
            task.title,
            task.status.value,
            task.source_status,
            deadline_kind,
            deadline_value,
            task.planned_for.isoformat() if task.planned_for else None,
            task.opportunity_for.isoformat() if task.opportunity_for else None,
            task.project_id,
            task.source_collection_ref,
            _timestamp(task.source_updated_at),
            int(task.blocked),
            task.priority.value if task.priority else None,
            task.source_priority,
            json.dumps(task.tags, ensure_ascii=False, separators=(",", ":")),
            _timestamp(task.source_created_at),
            task.source_location,
            floating.value.isoformat() if floating else None,
            task.deadline_source_timezone,
        ),
    )
    if task.description is not None:
        connection.execute(
            """INSERT INTO task_bodies (task_id, description) VALUES (?, ?)
               ON CONFLICT(task_id) DO UPDATE SET description=excluded.description""",
            (task.id, task.description),
        )
    elif replace_body:
        connection.execute("DELETE FROM task_bodies WHERE task_id = ?", (task.id,))


def _read_calendars(connection: sqlite3.Connection) -> list[Calendar]:
    rows = connection.execute("SELECT * FROM calendars ORDER BY id").fetchall()
    return [
        Calendar(
            id=row["id"],
            source=_source(row),
            name=row["name"],
            timezone=row["timezone"],
            source_updated_at=_parse_datetime(row["source_updated_at"]),
        )
        for row in rows
    ]


def _read_events(connection: sqlite3.Connection) -> list[CalendarEvent]:
    rows = connection.execute("SELECT * FROM calendar_events ORDER BY id").fetchall()
    events: list[CalendarEvent] = []
    for row in rows:
        if row["span_kind"] == "timed":
            span: EventSpan = TimedSpan(
                start_at=datetime.fromisoformat(row["start_at"]),
                end_at=datetime.fromisoformat(row["end_at"]),
                source_timezone=row["source_timezone"],
            )
        elif row["span_kind"] == "all_day":
            span = AllDaySpan(
                start_date=date.fromisoformat(row["start_date"]),
                end_date_exclusive=date.fromisoformat(row["end_date_exclusive"]),
            )
        else:
            raise ValueError("stored event span kind is invalid")
        original_start = _temporal_value(row["original_start_kind"], row["original_start_value"])
        events.append(
            CalendarEvent(
                id=row["id"],
                source=_source(row),
                calendar_id=row["calendar_id"],
                title=row["title"],
                span=span,
                status=row["status"],
                busy=None if row["busy"] is None else bool(row["busy"]),
                source_updated_at=_parse_datetime(row["source_updated_at"]),
                description=row["description"],
                location=row["location"],
                join_url=row["join_url"],
                participation=row["participation"],
                series_id=row["series_id"],
                original_start=original_start,
                equivalence_key=row["equivalence_key"],
            )
        )


    return events
def _read_emails(connection: sqlite3.Connection) -> list[EmailMessage]:
    rows = connection.execute("SELECT * FROM email_messages ORDER BY id").fetchall()
    messages: list[EmailMessage] = []
    for row in rows:
        recipients = connection.execute(
            "SELECT address, display_name FROM email_recipients "
            "WHERE message_id = ? ORDER BY position",
            (row["id"],),
        ).fetchall()
        sender = (
            EmailAddress(
                address=row["sender_address"],
                display_name=row["sender_display_name"],
            )
            if row["sender_address"] is not None
            else None
        )
        messages.append(
            EmailMessage(
                id=row["id"],
                source=_source(row),
                subject=row["subject"],
                sender=sender,
                recipients=[
                    EmailAddress(address=recipient["address"], display_name=recipient["display_name"])
                    for recipient in recipients
                ],
                received_at=_parse_datetime(row["received_at"]),
                preview=row["preview"],
                source_updated_at=_parse_datetime(row["source_updated_at"]),
            )
        )
    return messages



def _purge_uncovered_issue_tasks(
    connection: sqlite3.Connection, instance_id: str
) -> bool:
    rows = connection.execute(
        """SELECT f.task_id FROM issue_facts f
           WHERE f.instance_id = ? AND NOT EXISTS (
               SELECT 1 FROM issue_observations o
               JOIN issue_connection_repositories s
                 ON s.connection_id = o.connection_id AND s.repository_id = o.repository_id
               JOIN issue_connections c ON c.id = o.connection_id
               WHERE o.task_id = f.task_id AND s.enabled = 1 AND c.identity_active = 1
           )""",
        (instance_id,),
    ).fetchall()
    for row in rows:
        connection.execute("DELETE FROM task_records WHERE id = ?", (row["task_id"],))
    return bool(rows)


def _purge_ineligible_issue_tasks(
    connection: sqlite3.Connection, instance_id: str
) -> bool:
    principals = {
        row["external_identity"]
        for row in connection.execute(
            """SELECT DISTINCT a.external_identity FROM source_accounts a
               JOIN issue_connections c ON c.account_id = a.id
               WHERE a.instance_id = ? AND c.identity_active = 1""",
            (instance_id,),
        ).fetchall()
    }
    rows = connection.execute(
        """SELECT f.task_id, f.assignees_known, a.external_id
           FROM issue_facts f LEFT JOIN issue_assignees a ON a.task_id = f.task_id
           WHERE f.instance_id = ? ORDER BY f.task_id""",
        (instance_id,),
    ).fetchall()
    issue_assignees: dict[str, tuple[bool, set[str]]] = {}
    for row in rows:
        known, assignees = issue_assignees.setdefault(
            row["task_id"], (bool(row["assignees_known"]), set())
        )
        if row["external_id"] is not None:
            assignees.add(row["external_id"])
    purged = False
    for task_id, (known, assignees) in issue_assignees.items():
        if known and assignees and not assignees.intersection(principals):
            connection.execute("DELETE FROM task_records WHERE id = ?", (task_id,))
            purged = True
    return purged


def _issue_task_data_changed(
    connection: sqlite3.Connection,
    task: Task,
    fact: IssueFact,
    repository_id: str,
    workflow_status: TaskStatus | None,
    workflow_value: str | None,
) -> bool:
    stored_task = connection.execute(
        "SELECT * FROM task_records WHERE id = ?", (task.id,)
    ).fetchone()
    stored_fact = connection.execute(
        """SELECT * FROM issue_facts
           WHERE instance_id = ? AND external_issue_id = ?""",
        (task.source.instance_id, fact.external_id),
    ).fetchone()
    if stored_task is None or stored_fact is None or stored_fact["task_id"] != task.id:
        return True
    deadline_kind, deadline_value = _temporal_columns(task.deadline)
    expected_task = {
        "title": task.title,
        "status": task.status.value,
        "source_status": task.source_status,
        "source_url": task.source.source_url,
        "deadline_kind": deadline_kind,
        "deadline_value": deadline_value,
        "planned_for": None,
        "opportunity_for": None,
        "project_id": task.project_id,
        "source_collection_ref": task.source_collection_ref,
        "source_updated_at": _timestamp(task.source_updated_at),
        "blocked": 0,
        "priority": None,
        "source_priority": None,
        "tags_json": json.dumps(task.tags, ensure_ascii=False, separators=(",", ":")),
        "source_created_at": _timestamp(task.source_created_at),
        "source_location": None,
    }
    if any(stored_task[key] != value for key, value in expected_task.items()):
        return True
    expected_fact = {
        "repository_id": repository_id,
        "number": fact.number,
        "source_state": fact.source_state,
        "workflow_value": workflow_value,
        "workflow_status": workflow_status.value if workflow_status else None,
        "assignees_known": int(fact.assignees is not None),
        "deadline": fact.deadline.isoformat() if fact.deadline else None,
        "source_created_at": _timestamp(fact.source_created_at),
        "source_updated_at": _timestamp(fact.source_updated_at),
    }
    if any(stored_fact[key] != value for key, value in expected_fact.items()):
        return True
    stored_body = connection.execute(
        "SELECT description FROM task_bodies WHERE task_id = ?", (task.id,)
    ).fetchone()
    stored_description = stored_body["description"] if stored_body is not None else None
    if stored_description != fact.description:
        return True
    if fact.assignees is None:
        return False
    stored_assignees = {
        (row["external_id"], row["login"], row["display_name"])
        for row in connection.execute(
            """SELECT external_id, login, display_name FROM issue_assignees
               WHERE task_id = ?""",
            (task.id,),
        ).fetchall()
    }
    expected_assignees = {
        (assignee.external_id, assignee.login, assignee.display_name)
        for assignee in fact.assignees
    }
    return stored_assignees != expected_assignees


class SQLiteStore:
    """Typed SQLite persistence for canonical records and scoped source state."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self, create: bool = True) -> sqlite3.Connection:
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.path.parent.is_symlink() or self.path.is_symlink():
                raise OSError("SQLite storage path must not contain a symlink at its boundary")
            directory_metadata = self.path.parent.stat()
            if directory_metadata.st_uid != os.getuid():
                raise PermissionError("SQLite storage directory must be owned by the application user")
            os.chmod(self.path.parent, 0o700)
            if self.path.exists():
                file_metadata = self.path.stat()
                if not stat.S_ISREG(file_metadata.st_mode) or file_metadata.st_uid != os.getuid():
                    raise PermissionError("SQLite database must be a regular file owned by the application user")
                os.chmod(self.path, 0o600)
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            os.chmod(self.path, 0o600)
        else:
            if not self.path.is_file() or self.path.is_symlink():
                raise sqlite3.OperationalError("database file is missing or unsafe")
            connection = sqlite3.connect(
                self.path.resolve().as_uri() + "?mode=rw",
                uri=True,
                timeout=5,
                isolation_level=None,
            )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def initialize(self) -> None:
        with closing(self._connect()) as connection:
            while True:
                observed = connection.execute("PRAGMA user_version").fetchone()[0]
                rebuilding_accounts = observed == APPLE_REMINDERS_SCHEMA_VERSION - 1
                if rebuilding_accounts:
                    connection.execute("PRAGMA foreign_keys = OFF")
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    if version > len(_MIGRATIONS):
                        raise sqlite3.DatabaseError("database schema is newer than this application")
                    if version == len(_MIGRATIONS):
                        connection.execute("COMMIT")
                        return
                    if version != observed:
                        connection.execute("ROLLBACK")
                        continue
                    for statement in _MIGRATIONS[version]:
                        connection.execute(statement)
                    if rebuilding_accounts and connection.execute("PRAGMA foreign_key_check").fetchone():
                        raise sqlite3.IntegrityError("foreign key check failed during migration")
                    connection.execute(f"PRAGMA user_version = {version + 1}")
                    connection.execute("COMMIT")
                except Exception:
                    if connection.in_transaction:
                        connection.execute("ROLLBACK")
                    raise
                finally:
                    if rebuilding_accounts:
                        connection.execute("PRAGMA foreign_keys = ON")

    @staticmethod
    def _account_authorization(
        row: sqlite3.Row,
    ) -> tuple[SourceAccount, GoogleAuthorization]:
        account = SourceAccount(
            id=row["id"],
            provider=row["provider"],
            external_identity=row["external_identity"],
            display_name=row["display_name"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
        authorization = GoogleAuthorization(
            id=row["authorization_id"],
            account_id=row["authorization_account_id"],
            credential_ref=row["credential_ref"],
            status=row["status"],
            granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
            last_error_code=row["last_error_code"],
            revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
        )
        return account, authorization

    def list_google_authorizations(
        self,
    ) -> tuple[tuple[SourceAccount, GoogleAuthorization], ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT a.*, c.id AS authorization_id,
                          c.account_id AS authorization_account_id,
                          c.credential_ref, c.status, c.granted_scopes_json,
                          c.last_error_code, c.revocation_unconfirmed
                   FROM source_accounts AS a
                   JOIN google_authorizations AS c ON c.account_id = a.id
                   ORDER BY a.created_at, a.id"""
            ).fetchall()
        return tuple(self._account_authorization(row) for row in rows)

    def get_google_authorization(
        self, account_id: str
    ) -> tuple[SourceAccount, GoogleAuthorization] | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT a.*, c.id AS authorization_id,
                          c.account_id AS authorization_account_id,
                          c.credential_ref, c.status, c.granted_scopes_json,
                          c.last_error_code, c.revocation_unconfirmed
                   FROM source_accounts AS a
                   JOIN google_authorizations AS c ON c.account_id = a.id
                   WHERE a.id = ?""",
                (account_id,),
            ).fetchone()
        return self._account_authorization(row) if row is not None else None

    def find_google_account(self, external_identity: str) -> SourceAccount | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT * FROM source_accounts
                   WHERE provider = 'google' AND external_identity = ?""",
                (external_identity,),
            ).fetchone()
        return SourceAccount(**dict(row)) if row is not None else None

    def save_google_authorization(
        self, account: SourceAccount, authorization_value: GoogleAuthorization
    ) -> tuple[SourceAccount, GoogleAuthorization]:
        account_value = SourceAccount.model_validate(account)
        authorization = GoogleAuthorization.model_validate(authorization_value)
        if account_value.provider != "google":
            raise ValueError("only Google account metadata is supported")
        if account_value.id != authorization.account_id:
            raise ValueError("authorization account reference does not match")
        if authorization.status not in ("staging", "connected") or authorization.credential_ref is None:
            raise ValueError("a persisted authorization requires an opaque credential reference")
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                existing_account = database.execute(
                    """SELECT id, created_at FROM source_accounts
                       WHERE provider = 'google' AND external_identity = ?""",
                    (account_value.external_identity,),
                ).fetchone()
                if existing_account is None:
                    database.execute(
                        """INSERT INTO source_accounts
                           (id, provider, external_identity, display_name, created_at)
                           VALUES (?, 'google', ?, ?, ?)""",
                        (
                            account_value.id,
                            account_value.external_identity,
                            account_value.display_name,
                            account_value.created_at.isoformat(),
                        ),
                    )
                    stable_account_id = account_value.id
                    created_at = account_value.created_at
                else:
                    stable_account_id = existing_account["id"]
                    created_at = datetime.fromisoformat(existing_account["created_at"])
                    database.execute(
                        "UPDATE source_accounts SET display_name = ? WHERE id = ?",
                        (account_value.display_name, stable_account_id),
                    )
                if stable_account_id != authorization.account_id:
                    raise ValueError("Google identity resolved to a different account id")
                existing = database.execute(
                    """SELECT id, revocation_unconfirmed FROM google_authorizations
                       WHERE account_id = ?""",
                    (stable_account_id,),
                ).fetchone()
                stable_authorization_id = existing["id"] if existing else authorization.id
                prior_notice = bool(existing["revocation_unconfirmed"]) if existing else False
                database.execute(
                    """INSERT INTO google_authorizations
                       (id, account_id, credential_ref, status, granted_scopes_json,
                        last_error_code, revocation_unconfirmed)
                       VALUES (?, ?, ?, ?, ?, NULL, ?)
                       ON CONFLICT(account_id) DO UPDATE SET
                           credential_ref = excluded.credential_ref,
                           status = excluded.status,
                           granted_scopes_json = excluded.granted_scopes_json,
                           last_error_code = NULL""",
                    (
                        stable_authorization_id,
                        stable_account_id,
                        authorization.credential_ref,
                        authorization.status,
                        json.dumps(list(authorization.granted_scopes), separators=(",", ":")),
                        int(prior_notice or authorization.revocation_unconfirmed),
                    ),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return (
            account_value.model_copy(update={"id": stable_account_id, "created_at": created_at}),
            authorization.model_copy(
                update={"id": stable_authorization_id, "account_id": stable_account_id}
            ),
        )

    def complete_google_authorization(self, account_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET status = 'connected',
                   last_error_code = NULL
                   WHERE account_id = ? AND status = 'staging'
                   AND credential_ref IS NOT NULL""",
                (account_id,),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization is not staged")

    def mark_google_authorization_error(
        self, account_id: str, error_code: str, status: str | None = None
    ) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            if status is None:
                cursor = database.execute(
                    "UPDATE google_authorizations SET last_error_code = ? WHERE account_id = ?",
                    (error_code, account_id),
                )
            else:
                cursor = database.execute(
                    """UPDATE google_authorizations SET last_error_code = ?, status = ?
                       WHERE account_id = ?""",
                    (error_code, status, account_id),
                )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization does not exist")

    def begin_google_disconnect(self, account_id: str) -> GoogleAuthorization | None:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    "SELECT * FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                if row is None:
                    database.execute("ROLLBACK")
                    return None
                if row["status"] == "disconnected" and row["credential_ref"] is None:
                    database.execute("COMMIT")
                    return GoogleAuthorization(
                        id=row["id"],
                        account_id=row["account_id"],
                        credential_ref=None,
                        status="disconnected",
                        granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
                        last_error_code=row["last_error_code"],
                        revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
                    )
                database.execute(
                    """UPDATE google_authorizations SET status = 'disconnecting',
                       last_error_code = NULL WHERE account_id = ?""",
                    (account_id,),
                )
                database.execute(
                    """UPDATE calendar_sync_generation SET generation = generation + 1
                       WHERE account_id = ?""",
                    (account_id,),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return GoogleAuthorization(
            id=row["id"],
            account_id=row["account_id"],
            credential_ref=row["credential_ref"],
            status="disconnecting",
            granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
            last_error_code=None,
            revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
        )

    def finish_google_disconnect(
        self, account_id: str, *, revocation_unconfirmed: bool
    ) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET credential_ref = NULL,
                   status = 'disconnected', granted_scopes_json = '[]',
                   last_error_code = NULL, revocation_unconfirmed = ?
                   WHERE account_id = ? AND status = 'disconnecting'""",
                (int(revocation_unconfirmed), account_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization is not disconnecting")

    def fail_google_local_delete(self, account_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET status = 'local_delete_failed',
                   last_error_code = 'local_delete_failed' WHERE account_id = ?""",
                (account_id,),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization does not exist")

    def save_provider_instance(self, instance: ProviderInstance) -> ProviderInstance:
        value = ProviderInstance.model_validate(instance)
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                existing = database.execute(
                    "SELECT * FROM provider_instances WHERE provider = ? AND base_url = ?",
                    (value.provider, value.base_url),
                ).fetchone()
                if existing is not None:
                    if (
                        existing["api_root"] != value.api_root
                        or existing["web_root"] != value.web_root
                    ):
                        raise ValueError("provider instance endpoint identity conflicts")
                    if (
                        bool(existing["allow_private_network"]) != value.allow_private_network
                        or existing["ca_bundle_name"] != value.ca_bundle_name
                    ):
                        raise ValueError("provider instance network policy requires an explicit update")
                    if value.verified_at is not None and existing["verified_at"] is None:
                        database.execute(
                            "UPDATE provider_instances SET verified_at = ? WHERE id = ?",
                            (_timestamp(value.verified_at), existing["id"]),
                        )
                    row = database.execute(
                        "SELECT * FROM provider_instances WHERE id = ?", (existing["id"],)
                    ).fetchone()
                else:
                    id_conflict = database.execute(
                        "SELECT provider, base_url FROM provider_instances WHERE id = ?",
                        (value.id,),
                    ).fetchone()
                    if id_conflict is not None:
                        raise ValueError("provider instance ID belongs to another endpoint")
                    database.execute(
                        """INSERT INTO provider_instances (
                            id, provider, base_url, api_root, web_root, verified_at, created_at,
                            configuration_generation, identity_generation, data_generation,
                            allow_private_network, ca_bundle_name
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?)""",
                        (
                            value.id,
                            value.provider,
                            value.base_url,
                            value.api_root,
                            value.web_root,
                            _timestamp(value.verified_at),
                            _timestamp(value.created_at),
                            int(value.allow_private_network),
                            value.ca_bundle_name,
                        ),
                    )
                    row = database.execute(
                        "SELECT * FROM provider_instances WHERE id = ?", (value.id,)
                    ).fetchone()
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return ProviderInstance(
            **{
                **dict(row),
                "verified_at": _parse_datetime(row["verified_at"]),
                "created_at": _parse_datetime(row["created_at"]),
            }
        )

    def get_provider_instance(self, instance_id: str) -> ProviderInstance | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                "SELECT * FROM provider_instances WHERE id = ?", (instance_id,)
            ).fetchone()
        if row is None:
            return None
        return ProviderInstance(
            **{
                **dict(row),
                "verified_at": _parse_datetime(row["verified_at"]),
                "created_at": _parse_datetime(row["created_at"]),
            }
        )

    def update_provider_instance_network_policy(
        self,
        instance_id: str,
        *,
        allow_private_network: bool,
        ca_bundle_name: str | None,
        expected_configuration_generation: int,
    ) -> ProviderInstance:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    "SELECT * FROM provider_instances WHERE id = ?", (instance_id,)
                ).fetchone()
                if row is None:
                    raise KeyError("provider instance not found")
                current = ProviderInstance(
                    **{
                        **dict(row),
                        "verified_at": _parse_datetime(row["verified_at"]),
                        "created_at": _parse_datetime(row["created_at"]),
                    }
                )
                if current.configuration_generation != expected_configuration_generation:
                    raise ValueError("provider instance revision conflict")
                updated = current.model_copy(
                    update={
                        "allow_private_network": allow_private_network,
                        "ca_bundle_name": ca_bundle_name,
                    }
                )
                updated = ProviderInstance.model_validate(updated)
                changed = (
                    current.allow_private_network != updated.allow_private_network
                    or current.ca_bundle_name != updated.ca_bundle_name
                )
                if changed:
                    database.execute(
                        """UPDATE provider_instances
                           SET allow_private_network = ?, ca_bundle_name = ?,
                               configuration_generation = configuration_generation + 1
                           WHERE id = ?""",
                        (
                            int(updated.allow_private_network),
                            updated.ca_bundle_name,
                            instance_id,
                        ),
                    )
                    database.execute(
                        """UPDATE issue_repository_states
                           SET issue_phase = 'pending', workflow_phase = 'pending',
                               issues_complete = 0, workflow_complete = 0,
                               eligibility_complete = 0
                           WHERE repository_id IN (
                               SELECT id FROM issue_repositories WHERE instance_id = ?
                           ) AND connection_id IN (
                               SELECT c.id FROM issue_connections c
                               JOIN source_accounts a ON a.id = c.account_id
                               WHERE a.instance_id = ?
                           )""",
                        (instance_id, instance_id),
                    )
                saved = database.execute(
                    "SELECT * FROM provider_instances WHERE id = ?", (instance_id,)
                ).fetchone()
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return ProviderInstance(
            **{
                **dict(saved),
                "verified_at": _parse_datetime(saved["verified_at"]),
                "created_at": _parse_datetime(saved["created_at"]),
            }
        )

    def list_provider_instances(self) -> tuple[ProviderInstance, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                "SELECT * FROM provider_instances ORDER BY provider, base_url"
            ).fetchall()
        return tuple(
            ProviderInstance(
                **{
                    **dict(row),
                    "verified_at": _parse_datetime(row["verified_at"]),
                    "created_at": _parse_datetime(row["created_at"]),
                }
            )
            for row in rows
        )

    def list_issue_connections(
        self,
    ) -> tuple[tuple[IssueConnection, SourceAccount, ProviderInstance], ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT c.id AS connection_id, a.id AS account_id, p.id AS instance_id
                   FROM issue_connections c
                   JOIN source_accounts a ON a.id = c.account_id
                   JOIN provider_instances p ON p.id = a.instance_id
                   ORDER BY p.provider, p.base_url, a.display_name, c.id"""
            ).fetchall()
            accounts = {
                row["account_id"]: database.execute(
                    "SELECT * FROM source_accounts WHERE id = ?", (row["account_id"],)
                ).fetchone()
                for row in rows
            }
        values = []
        for row in rows:
            account_row = accounts[row["account_id"]]
            account = SourceAccount(
                **{
                    **dict(account_row),
                    "created_at": datetime.fromisoformat(account_row["created_at"]),
                }
            )
            connection = self.get_issue_connection(row["connection_id"])
            instance = self.get_provider_instance(row["instance_id"])
            if connection is None or instance is None:
                raise sqlite3.DatabaseError("issue connection metadata changed during read")
            values.append((connection, account, instance))
        return tuple(values)

    def list_issue_repositories(self, instance_id: str) -> tuple[IssueRepository, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT id, instance_id, external_id, name, path, web_path, project_id,
                          workflow_kind, workflow_external_id, configuration_revision
                   FROM issue_repositories WHERE instance_id = ? ORDER BY path""",
                (instance_id,),
            ).fetchall()
        return tuple(IssueRepository(**dict(row)) for row in rows)

    def issue_repository_selections(self, connection_id: str) -> dict[str, bool]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT repository_id, enabled FROM issue_connection_repositories
                   WHERE connection_id = ?""",
                (connection_id,),
            ).fetchall()
        return {row["repository_id"]: bool(row["enabled"]) for row in rows}

    def list_issue_sync_targets(self) -> tuple[IssueSyncTarget, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT c.id AS connection_id, a.id AS account_id, p.id AS instance_id,
                          r.id AS repository_id
                   FROM issue_connection_repositories s
                   JOIN issue_connections c ON c.id = s.connection_id
                   JOIN source_accounts a ON a.id = c.account_id
                   JOIN provider_instances p ON p.id = a.instance_id
                   JOIN issue_repositories r ON r.id = s.repository_id
                   WHERE s.enabled = 1 AND c.enabled = 1 AND c.identity_active = 1
                     AND c.auth_state = 'connected' AND p.verified_at IS NOT NULL
                   ORDER BY p.provider, p.id, r.path, c.id"""
            ).fetchall()
        targets: list[IssueSyncTarget] = []
        for row in rows:
            instance = self.get_provider_instance(row["instance_id"])
            connection = self.get_issue_connection(row["connection_id"])
            repository = self.get_issue_repository(row["repository_id"])
            with closing(self._connect(create=False)) as database:
                account_row = database.execute(
                    "SELECT * FROM source_accounts WHERE id = ?", (row["account_id"],)
                ).fetchone()
            if instance is None or connection is None or repository is None or account_row is None:
                continue
            account = SourceAccount(
                **{
                    **dict(account_row),
                    "created_at": datetime.fromisoformat(account_row["created_at"]),
                }
            )
            states = self.get_issue_repository_states(repository.id)
            state = next((item for item in states if item.connection_id == connection.id), None)
            targets.append(IssueSyncTarget(instance, account, connection, repository, state))
        return tuple(targets)

    def list_issue_credential_cleanup(self) -> tuple[IssueCredentialCleanup, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT id, instance_id, connection_id, credential_kind, credential_ref,
                          error_code FROM issue_credential_cleanup ORDER BY id"""
            ).fetchall()
        return tuple(IssueCredentialCleanup(**dict(row)) for row in rows)

    def mark_issue_credential_cleanup_failed(self, cleanup_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    """UPDATE issue_credential_cleanup SET error_code = 'local_delete_failed'
                       WHERE id = ? RETURNING connection_id""",
                    (cleanup_id,),
                ).fetchone()
                if row is not None:
                    database.execute(
                        "UPDATE issue_connections SET error_code = 'local_delete_failed' WHERE id = ?",
                        (row["connection_id"],),
                    )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def complete_issue_credential_cleanup(self, cleanup_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    """SELECT connection_id FROM issue_credential_cleanup WHERE id = ?""",
                    (cleanup_id,),
                ).fetchone()
                if row is not None:
                    database.execute(
                        "DELETE FROM issue_credential_cleanup WHERE id = ?", (cleanup_id,)
                    )
                    remaining = database.execute(
                        "SELECT 1 FROM issue_credential_cleanup WHERE connection_id = ? LIMIT 1",
                        (row["connection_id"],),
                    ).fetchone()
                    if remaining is None:
                        database.execute(
                            """UPDATE issue_connections SET error_code = NULL
                               WHERE id = ? AND auth_state = 'disconnected'
                                 AND error_code = 'local_delete_failed'""",
                            (row["connection_id"],),
                        )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
    def issue_principal_retry_after(
        self, instance_id: str, principal_id: str
    ) -> datetime | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT retry_after_at FROM issue_api_budgets
                   WHERE instance_id = ? AND principal_id = ?""",
                (instance_id, principal_id),
            ).fetchone()
        return _parse_datetime(row["retry_after_at"]) if row is not None else None


    def save_verified_issue_account(self, account: SourceAccount) -> SourceAccount:
        value = SourceAccount.model_validate(account)
        if value.provider not in ("github", "gitlab") or value.instance_id is None:
            raise ValueError("issue accounts require an instance-scoped provider identity")
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                instance = database.execute(
                    "SELECT provider, verified_at FROM provider_instances WHERE id = ?",
                    (value.instance_id,),
                ).fetchone()
                if (
                    instance is None
                    or instance["provider"] != value.provider
                    or instance["verified_at"] is None
                ):
                    raise ValueError("a verified provider instance is required")
                existing = database.execute(
                    """SELECT id, created_at FROM source_accounts
                       WHERE provider = ? AND instance_id = ? AND external_identity = ?""",
                    (value.provider, value.instance_id, value.external_identity),
                ).fetchone()
                if existing is None:
                    database.execute(
                        """INSERT INTO source_accounts
                           (id, provider, external_identity, display_name, created_at, instance_id)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            value.id,
                            value.provider,
                            value.external_identity,
                            value.display_name,
                            _timestamp(value.created_at),
                            value.instance_id,
                        ),
                    )
                    account_id = value.id
                    created_at = value.created_at
                else:
                    account_id = existing["id"]
                    created_at = datetime.fromisoformat(existing["created_at"])
                    database.execute(
                        "UPDATE source_accounts SET display_name = ? WHERE id = ?",
                        (value.display_name, account_id),
                    )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return value.model_copy(update={"id": account_id, "created_at": created_at})

    def save_issue_connection(self, connection_value: IssueConnection) -> IssueConnection:
        value = IssueConnection.model_validate(connection_value)
        if value.auth_state == "disconnected" and (
            value.enabled
            or value.identity_active
            or value.credential_ref is not None
            or value.workflow_credential_ref is not None
        ):
            raise ValueError("disconnected connections cannot remain enabled or retain credentials")
        if value.auth_state == "connected" and value.credential_ref is None:
            raise ValueError("connected issue connections require an opaque credential reference")
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                account = database.execute(
                    """SELECT a.provider, a.instance_id, i.verified_at
                       FROM source_accounts a
                       JOIN provider_instances i ON i.id = a.instance_id
                       WHERE a.id = ?""",
                    (value.account_id,),
                ).fetchone()
                if account is None or account["verified_at"] is None:
                    raise ValueError("verified issue account does not exist")
                existing = database.execute(
                    "SELECT * FROM issue_connections WHERE id = ?", (value.id,)
                ).fetchone()
                if existing is not None and existing["account_id"] != value.account_id:
                    raise ValueError("issue connection identity cannot be rebound")
                if existing is not None:
                    credential_kinds = (
                        ("github_issues" if account["provider"] == "github" else "gitlab",
                         existing["credential_ref"], value.credential_ref),
                        ("github_projects", existing["workflow_credential_ref"], value.workflow_credential_ref),
                    )
                    for kind, old_ref, new_ref in credential_kinds:
                        if old_ref and old_ref != new_ref:
                            cleanup_id = str(
                                uuid5(
                                    NAMESPACE_URL,
                                    f"issue-credential-cleanup:{kind}:{old_ref}",
                                )
                            )
                            database.execute(
                                """INSERT OR IGNORE INTO issue_credential_cleanup
                                   (id, instance_id, connection_id, credential_kind, credential_ref)
                                   VALUES (?, ?, ?, ?, ?)""",
                                (
                                    cleanup_id,
                                    account["instance_id"],
                                    value.id,
                                    kind,
                                    old_ref,
                                ),
                            )
                old_active = bool(existing["identity_active"]) if existing is not None else False
                old_enabled = bool(existing["enabled"]) if existing is not None else False
                generation = (int(existing["generation"]) + 1) if existing is not None else 0
                database.execute(
                    """INSERT INTO issue_connections (
                        id, account_id, auth_kind, enabled, identity_active, auth_state,
                        credential_ref, workflow_credential_ref, verified_permissions_json,
                        error_code, generation
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        auth_kind=excluded.auth_kind, enabled=excluded.enabled,
                        identity_active=excluded.identity_active, auth_state=excluded.auth_state,
                        credential_ref=excluded.credential_ref,
                        workflow_credential_ref=excluded.workflow_credential_ref,
                        verified_permissions_json=excluded.verified_permissions_json,
                        error_code=excluded.error_code, generation=excluded.generation""",
                    (
                        value.id,
                        value.account_id,
                        value.auth_kind,
                        int(value.enabled),
                        int(value.identity_active),
                        value.auth_state,
                        value.credential_ref,
                        value.workflow_credential_ref,
                        json.dumps(value.verified_permissions, separators=(",", ":")),
                        value.error_code,
                        generation,
                    ),
                )
                identity_changed = old_active != value.identity_active
                if identity_changed:
                    database.execute(
                        """UPDATE provider_instances SET identity_generation = identity_generation + 1,
                           configuration_generation = configuration_generation + 1 WHERE id = ?""",
                        (account["instance_id"],),
                    )
                elif old_enabled != value.enabled:
                    database.execute(
                        """UPDATE provider_instances SET configuration_generation =
                           configuration_generation + 1 WHERE id = ?""",
                        (account["instance_id"],),
                    )
                purged = (
                    _purge_ineligible_issue_tasks(database, account["instance_id"])
                    if identity_changed
                    else False
                )
                if not value.enabled or not value.identity_active or value.auth_state == "disconnected":
                    database.execute(
                        """UPDATE issue_connection_repositories
                           SET enabled = 0, generation = generation + 1,
                               attempt_generation = attempt_generation + 1
                           WHERE connection_id = ?""",
                        (value.id,),
                    )
                    database.execute(
                        "DELETE FROM issue_observations WHERE connection_id = ?", (value.id,)
                    )
                    database.execute(
                        """UPDATE issue_repository_states SET issue_phase = 'disabled',
                           workflow_phase = 'disabled', issues_complete = 0,
                           workflow_complete = 0, eligibility_complete = 0
                           WHERE connection_id = ?""",
                        (value.id,),
                    )
                    purged = _purge_uncovered_issue_tasks(
                        database, account["instance_id"]
                    ) or purged
                if identity_changed or purged:
                    database.execute(
                        """UPDATE provider_instances SET data_generation = data_generation + 1
                           WHERE id = ?""",
                        (account["instance_id"],),
                    )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return value.model_copy(update={"generation": generation})

    def get_issue_connection(self, connection_id: str) -> IssueConnection | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                "SELECT * FROM issue_connections WHERE id = ?", (connection_id,)
            ).fetchone()
        if row is None:
            return None
        return IssueConnection(
            id=row["id"],
            account_id=row["account_id"],
            auth_kind=row["auth_kind"],
            enabled=bool(row["enabled"]),
            identity_active=bool(row["identity_active"]),
            auth_state=row["auth_state"],
            credential_ref=row["credential_ref"],
            workflow_credential_ref=row["workflow_credential_ref"],
            verified_permissions=tuple(json.loads(row["verified_permissions_json"])),
            error_code=row["error_code"],
            generation=row["generation"],
        )

    def get_issue_repository(self, repository_id: str) -> IssueRepository | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT id, instance_id, external_id, name, path, web_path, project_id,
                          workflow_kind, workflow_external_id, configuration_revision
                   FROM issue_repositories WHERE id = ?""",
                (repository_id,),
            ).fetchone()
        return IssueRepository(**dict(row)) if row is not None else None

    def get_issue_workflow_mappings(
        self, repository_id: str
    ) -> tuple[IssueWorkflowMapping, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT external_value, task_status FROM issue_workflow_mappings
                   WHERE repository_id = ? ORDER BY external_value""",
                (repository_id,),
            ).fetchall()
        return tuple(
            IssueWorkflowMapping(
                external_value=row["external_value"],
                task_status=TaskStatus(row["task_status"]),
            )
            for row in rows
        )

    def list_projects(self) -> tuple[Project, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                "SELECT id, name, display_color FROM projects ORDER BY name, id"
            ).fetchall()
        return tuple(Project(**dict(row)) for row in rows)

    def get_issue_repository_states(
        self, repository_id: str
    ) -> tuple[IssueRepositoryState, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT st.*, c.account_id, r.workflow_kind
                   FROM issue_repository_states st
                   JOIN issue_connections c ON c.id = st.connection_id
                   JOIN issue_repositories r ON r.id = st.repository_id
                   WHERE st.repository_id = ? ORDER BY st.connection_id""",
                (repository_id,),
            ).fetchall()
        return tuple(
            IssueRepositoryState(
                connection_id=row["connection_id"],
                account_id=row["account_id"],
                repository_id=row["repository_id"],
                issue_phase=row["issue_phase"],
                workflow_phase=row["workflow_phase"],
                selection_generation=row["selection_generation"],
                configuration_generation=row["configuration_generation"],
                identity_generation=row["identity_generation"],
                data_generation=row["data_generation"],
                connection_generation=row["connection_generation"],
                repository_revision=row["repository_revision"],
                issue_last_attempt_at=_parse_datetime(row["issue_last_attempt_at"]),
                issue_last_success_at=_parse_datetime(row["issue_last_success_at"]),
                workflow_last_attempt_at=_parse_datetime(row["workflow_last_attempt_at"]),
                workflow_last_success_at=_parse_datetime(row["workflow_last_success_at"]),
                issues_complete=bool(row["issues_complete"]),
                workflow_complete=bool(row["workflow_complete"]),
                eligibility_complete=bool(row["eligibility_complete"]),
                issue_error_code=row["issue_error_code"],
                workflow_error_code=row["workflow_error_code"],
                retry_after_at=_parse_datetime(row["retry_after_at"]),
                workflow_configured=row["workflow_kind"] is not None,
            )
            for row in rows
        )

    def get_issue_repository_states_for_connection(
        self, connection_id: str
    ) -> tuple[IssueRepositoryState, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT st.*, c.account_id, r.workflow_kind
                   FROM issue_repository_states st
                   JOIN issue_connections c ON c.id = st.connection_id
                   JOIN issue_repositories r ON r.id = st.repository_id
                   WHERE st.connection_id = ? ORDER BY st.repository_id""",
                (connection_id,),
            ).fetchall()
        return tuple(
            IssueRepositoryState(
                connection_id=row["connection_id"],
                account_id=row["account_id"],
                repository_id=row["repository_id"],
                issue_phase=row["issue_phase"],
                workflow_phase=row["workflow_phase"],
                selection_generation=row["selection_generation"],
                configuration_generation=row["configuration_generation"],
                identity_generation=row["identity_generation"],
                data_generation=row["data_generation"],
                connection_generation=row["connection_generation"],
                repository_revision=row["repository_revision"],
                issue_last_attempt_at=_parse_datetime(row["issue_last_attempt_at"]),
                issue_last_success_at=_parse_datetime(row["issue_last_success_at"]),
                workflow_last_attempt_at=_parse_datetime(row["workflow_last_attempt_at"]),
                workflow_last_success_at=_parse_datetime(row["workflow_last_success_at"]),
                issues_complete=bool(row["issues_complete"]),
                workflow_complete=bool(row["workflow_complete"]),
                eligibility_complete=bool(row["eligibility_complete"]),
                issue_error_code=row["issue_error_code"],
                workflow_error_code=row["workflow_error_code"],
                retry_after_at=_parse_datetime(row["retry_after_at"]),
                workflow_configured=row["workflow_kind"] is not None,
            )
            for row in rows
        )

    def configure_issue_repository(
        self,
        repository: IssueRepository,
        workflow_mappings: Sequence[IssueWorkflowMapping] = (),
        *,
        expected_revision: int | None = None,
        new_project_name: str | None = None,
    ) -> IssueRepository:
        value = IssueRepository.model_validate(repository)
        if new_project_name is not None:
            if value.project_id is not None or not new_project_name.strip() or len(new_project_name) > 160:
                raise ValueError("new project name is invalid")
            project_id = str(uuid4())
            new_project = Project(id=project_id, name=new_project_name.strip())
        else:
            project_id = value.project_id
            new_project = None
        mappings = [IssueWorkflowMapping.model_validate(item) for item in workflow_mappings]
        if value.workflow_kind is None and mappings:
            raise ValueError("workflow mappings require one selected workflow")
        mapping_values = {item.external_value: item.task_status for item in mappings}
        if len(mapping_values) != len(mappings):
            raise ValueError("workflow mapping values must be unique")
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                instance = database.execute(
                    "SELECT verified_at FROM provider_instances WHERE id = ?",
                    (value.instance_id,),
                ).fetchone()
                if instance is None or instance["verified_at"] is None:
                    raise ValueError("verified provider instance does not exist")
                if (
                    project_id is not None
                    and new_project is None
                    and database.execute(
                        "SELECT 1 FROM projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    is None
                ):
                    raise ValueError("issue repository project does not exist")
                existing = database.execute(
                    """SELECT id, instance_id, external_id, name, path, web_path, project_id,
                              workflow_kind, workflow_external_id, configuration_revision
                       FROM issue_repositories WHERE instance_id = ? AND external_id = ?""",
                    (value.instance_id, value.external_id),
                ).fetchone()
                if existing is None:
                    if expected_revision not in (None, 0):
                        raise ValueError("issue repository revision conflict")
                    stable_id = value.id
                    revision = 1
                    changed = True
                else:
                    stable_id = existing["id"]
                    revision = int(existing["configuration_revision"])
                    if expected_revision is None or expected_revision != revision:
                        raise ValueError("issue repository revision conflict")
                    old_mappings = {
                        row["external_value"]: row["task_status"]
                        for row in database.execute(
                            "SELECT external_value, task_status FROM issue_workflow_mappings WHERE repository_id = ?",
                            (stable_id,),
                        ).fetchall()
                    }
                    changed = any(
                        existing[field] != candidate
                        for field, candidate in (
                            ("name", value.name),
                            ("path", value.path),
                            ("web_path", value.web_path),
                            ("project_id", project_id),
                            ("workflow_kind", value.workflow_kind),
                            ("workflow_external_id", value.workflow_external_id),
                        )
                    ) or old_mappings != {
                        key: status.value for key, status in mapping_values.items()
                    }
                    if changed:
                        revision += 1
                if new_project is not None:
                    database.execute(
                        "INSERT INTO projects (id, name, display_color) VALUES (?, ?, NULL)",
                        (new_project.id, new_project.name),
                    )
                database.execute(
                    """INSERT INTO issue_repositories (
                        id, instance_id, external_id, name, path, web_path, project_id,
                        workflow_kind, workflow_external_id, configuration_revision
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(instance_id, external_id) DO UPDATE SET
                        name=excluded.name, path=excluded.path, web_path=excluded.web_path,
                        project_id=excluded.project_id, workflow_kind=excluded.workflow_kind,
                        workflow_external_id=excluded.workflow_external_id,
                        configuration_revision=excluded.configuration_revision""",
                    (
                        stable_id,
                        value.instance_id,
                        value.external_id,
                        value.name,
                        value.path,
                        value.web_path,
                        project_id,
                        value.workflow_kind,
                        value.workflow_external_id,
                        revision,
                    ),
                )
                if changed:
                    database.execute(
                        "DELETE FROM issue_workflow_mappings WHERE repository_id = ?",
                        (stable_id,),
                    )
                    database.executemany(
                        """INSERT INTO issue_workflow_mappings
                           (repository_id, external_value, task_status) VALUES (?, ?, ?)""",
                        [(stable_id, key, status.value) for key, status in mapping_values.items()],
                    )
                    database.execute(
                        """UPDATE provider_instances SET configuration_generation =
                           configuration_generation + 1 WHERE id = ?""",
                        (value.instance_id,),
                    )
                    instance_generation = database.execute(
                        "SELECT configuration_generation FROM provider_instances WHERE id = ?",
                        (value.instance_id,),
                    ).fetchone()[0]
                    database.execute(
                        """UPDATE issue_repository_states
                           SET workflow_phase = 'pending', workflow_complete = 0,
                               configuration_generation = ?, workflow_error_code = NULL
                           WHERE repository_id = ?""",
                        (instance_generation, stable_id),
                    )
                    current_facts = database.execute(
                        """SELECT f.task_id, f.workflow_value
                           FROM issue_facts f WHERE f.repository_id = ?""",
                        (stable_id,),
                    ).fetchall()
                    purged_terminal = False
                    for fact in current_facts:
                        mapped = mapping_values.get(fact["workflow_value"])
                        if mapped in (TaskStatus.DONE, TaskStatus.CANCELED):
                            database.execute(
                                "DELETE FROM task_records WHERE id = ?", (fact["task_id"],)
                            )
                            purged_terminal = True
                        else:
                            database.execute(
                                """UPDATE issue_facts SET workflow_status = ? WHERE task_id = ?""",
                                (mapped.value if mapped else None, fact["task_id"]),
                            )
                            database.execute(
                                """UPDATE task_records SET status = ?, source_status = ?,
                                   project_id = ? WHERE id = ?""",
                                (
                                    mapped.value if mapped else TaskStatus.UNKNOWN.value,
                                    fact["workflow_value"],
                                    project_id,
                                    fact["task_id"],
                                ),
                            )
                    if purged_terminal:
                        database.execute(
                            """UPDATE provider_instances SET data_generation = data_generation + 1
                               WHERE id = ?""",
                            (value.instance_id,),
                        )
                configured = database.execute(
                    """SELECT id, instance_id, external_id, name, path, web_path, project_id,
                              workflow_kind, workflow_external_id, configuration_revision
                       FROM issue_repositories WHERE id = ?""",
                    (stable_id,),
                ).fetchone()
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return IssueRepository(**dict(configured))

    def set_issue_repository_selection(
        self, connection_id: str, repository_id: str, *, enabled: bool
    ) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    """SELECT c.account_id, c.enabled AS connection_enabled,
                              c.identity_active, c.auth_state, a.instance_id,
                              r.instance_id AS repository_instance_id, r.project_id
                       FROM issue_connections c
                       JOIN source_accounts a ON a.id = c.account_id
                       JOIN issue_repositories r ON r.id = ?
                       WHERE c.id = ?""",
                    (repository_id, connection_id),
                ).fetchone()
                if row is None or row["instance_id"] != row["repository_instance_id"]:
                    raise KeyError("issue connection or repository not found")
                if enabled and (
                    not row["connection_enabled"]
                    or not row["identity_active"]
                    or row["auth_state"] != "connected"
                    or row["project_id"] is None
                ):
                    raise ValueError("repository selection requires a connected identity and project mapping")
                existing = database.execute(
                    """SELECT enabled, generation, attempt_generation FROM issue_connection_repositories
                       WHERE connection_id = ? AND repository_id = ?""",
                    (connection_id, repository_id),
                ).fetchone()
                if existing is None or bool(existing["enabled"]) != enabled:
                    generation = int(existing["generation"]) + 1 if existing else 1
                    attempt_generation = (
                        int(existing["attempt_generation"]) + 1 if existing else 1
                    )
                    database.execute(
                        """INSERT INTO issue_connection_repositories
                           (connection_id, repository_id, enabled, generation, attempt_generation)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(connection_id, repository_id) DO UPDATE SET
                               enabled=excluded.enabled, generation=excluded.generation,
                               attempt_generation=excluded.attempt_generation""",
                        (connection_id, repository_id, int(enabled), generation, attempt_generation),
                    )
                    database.execute(
                        """UPDATE provider_instances SET configuration_generation =
                           configuration_generation + 1 WHERE id = ?""",
                        (row["instance_id"],),
                    )
                    if not enabled:
                        database.execute(
                            """UPDATE issue_repository_states SET issue_phase = 'disabled',
                               workflow_phase = 'disabled', issues_complete = 0,
                               workflow_complete = 0, eligibility_complete = 0
                               WHERE connection_id = ? AND repository_id = ?""",
                            (connection_id, repository_id),
                        )
                        database.execute(
                            """DELETE FROM issue_observations
                               WHERE connection_id = ? AND repository_id = ?""",
                            (connection_id, repository_id),
                        )
                        if _purge_uncovered_issue_tasks(database, row["instance_id"]):
                            database.execute(
                                """UPDATE provider_instances SET data_generation = data_generation + 1
                                   WHERE id = ?""",
                                (row["instance_id"],),
                            )
                    else:
                        database.execute(
                            """INSERT INTO issue_repository_states (
                                connection_id, repository_id, issue_phase, workflow_phase,
                                issues_complete, workflow_complete, eligibility_complete,
                                configuration_generation, identity_generation, data_generation,
                                connection_generation, selection_generation, repository_revision
                            )
                            SELECT ?, ?, 'pending', 'pending', 0, 0, 0,
                                   p.configuration_generation, p.identity_generation,
                                   p.data_generation, c.generation, s.generation,
                                   r.configuration_revision
                            FROM provider_instances p, issue_connections c,
                                 issue_repositories r, issue_connection_repositories s
                            WHERE p.id = ? AND c.id = ? AND r.id = ?
                              AND s.connection_id = ? AND s.repository_id = ?
                            ON CONFLICT(connection_id, repository_id) DO UPDATE SET
                                issue_phase='pending', workflow_phase='pending',
                                issues_complete=0, workflow_complete=0,
                                eligibility_complete=0,
                                configuration_generation=excluded.configuration_generation,
                                identity_generation=excluded.identity_generation,
                                data_generation=excluded.data_generation,
                                connection_generation=excluded.connection_generation,
                                selection_generation=excluded.selection_generation,
                                repository_revision=excluded.repository_revision""",
                            (
                                connection_id,
                                repository_id,
                                row["instance_id"],
                                connection_id,
                                repository_id,
                                connection_id,
                                repository_id,
                            ),
                        )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def get_issue_reconciliation_cursor(
        self, connection_id: str, repository_id: str
    ) -> IssueReconciliationCursor:
        """Advance attempt ordering without invalidating selected observations."""
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                cursor = database.execute(
                    """UPDATE issue_connection_repositories
                       SET attempt_generation = attempt_generation + 1
                       WHERE connection_id = ? AND repository_id = ? AND enabled = 1
                         AND EXISTS (
                             SELECT 1 FROM issue_connections c
                             JOIN source_accounts a ON a.id = c.account_id
                             JOIN provider_instances p ON p.id = a.instance_id
                             WHERE c.id = ? AND c.enabled = 1 AND c.identity_active = 1
                               AND c.auth_state = 'connected' AND p.verified_at IS NOT NULL
                         )""",
                    (connection_id, repository_id, connection_id),
                )
                if cursor.rowcount != 1:
                    raise KeyError("issue repository is not enabled for a verified connection")
                row = database.execute(
                    """SELECT c.id AS connection_id, r.id AS repository_id,
                              p.configuration_generation, p.identity_generation, p.data_generation,
                              c.generation AS connection_generation,
                              s.generation AS selection_generation, s.attempt_generation,
                              r.commit_generation, r.configuration_revision
                       FROM issue_connections c
                       JOIN source_accounts a ON a.id = c.account_id
                       JOIN provider_instances p ON p.id = a.instance_id
                       JOIN issue_connection_repositories s ON s.connection_id = c.id
                       JOIN issue_repositories r ON r.id = s.repository_id
                       WHERE c.id = ? AND r.id = ?""",
                    (connection_id, repository_id),
                ).fetchone()
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return IssueReconciliationCursor(
            connection_id=row["connection_id"],
            repository_id=row["repository_id"],
            configuration_generation=row["configuration_generation"],
            identity_generation=row["identity_generation"],
            data_generation=row["data_generation"],
            connection_generation=row["connection_generation"],
            attempt_generation=row["attempt_generation"],
            selection_generation=row["selection_generation"],
            repository_revision=row["configuration_revision"],
            commit_generation=row["commit_generation"],
        )

    def reconcile_issue_repository(self, batch_value: IssueRepositoryBatch) -> bool:
        batch = IssueRepositoryBatch.model_validate(batch_value)
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                scope = database.execute(
                    """SELECT c.account_id, c.enabled AS connection_enabled,
                              c.identity_active, c.auth_state, c.generation AS connection_generation,
                              a.instance_id, p.provider, p.web_root,
                              a.external_identity AS principal_id,
                              p.configuration_generation, p.identity_generation,
                              p.data_generation, p.verified_at,
                              s.enabled AS selection_enabled, s.generation AS selection_generation,
                              s.attempt_generation,
                              r.id AS repository_id, r.instance_id AS repository_instance_id,
                              r.external_id AS repository_external_id, r.name AS repository_name,
                              r.path AS repository_path, r.web_path AS repository_web_path,
                              r.configuration_revision, r.commit_generation, r.project_id, r.workflow_kind,
                              r.workflow_external_id
                       FROM issue_connections c
                       JOIN source_accounts a ON a.id = c.account_id
                       JOIN provider_instances p ON p.id = a.instance_id
                       JOIN issue_connection_repositories s ON s.connection_id = c.id
                       JOIN issue_repositories r ON r.id = s.repository_id
                       WHERE c.id = ? AND r.id = ?""",
                    (batch.connection_id, batch.repository_id),
                ).fetchone()
                if scope is None:
                    database.execute("ROLLBACK")
                    return False
                expected = (
                    batch.configuration_generation,
                    batch.identity_generation,
                    batch.data_generation,
                    batch.connection_generation,
                    batch.attempt_generation,
                    batch.commit_generation,
                    batch.selection_generation,
                    batch.repository_revision,
                )
                current = (
                    scope["configuration_generation"],
                    scope["identity_generation"],
                    scope["data_generation"],
                    scope["connection_generation"],
                    scope["attempt_generation"],
                    scope["commit_generation"],
                    scope["selection_generation"],
                    scope["configuration_revision"],
                )
                if (
                    current != expected
                    or not scope["connection_enabled"]
                    or not scope["identity_active"]
                    or scope["auth_state"] != "connected"
                    or not scope["selection_enabled"]
                    or scope["verified_at"] is None
                    or scope["instance_id"] != scope["repository_instance_id"]
                ):
                    database.execute("ROLLBACK")
                    return False
                mappings = {
                    row["external_value"]: TaskStatus(row["task_status"])
                    for row in database.execute(
                        """SELECT external_value, task_status FROM issue_workflow_mappings
                           WHERE repository_id = ?""",
                        (batch.repository_id,),
                    ).fetchall()
                }
                principal_ids = {
                    row["external_identity"]
                    for row in database.execute(
                        """SELECT DISTINCT a.external_identity FROM source_accounts a
                           JOIN issue_connections c ON c.account_id = a.id
                           WHERE a.instance_id = ? AND c.identity_active = 1""",
                        (scope["instance_id"],),
                    ).fetchall()
                }
                repo = IssueRepository(
                    id=scope["repository_id"],
                    instance_id=scope["instance_id"],
                    external_id=scope["repository_external_id"],
                    name=scope["repository_name"],
                    path=scope["repository_path"],
                    web_path=scope["repository_web_path"],
                    project_id=scope["project_id"],
                    workflow_kind=scope["workflow_kind"],
                    workflow_external_id=scope["workflow_external_id"],
                    configuration_revision=scope["configuration_revision"],
                )
                prior_state = database.execute(
                    """SELECT issue_last_success_at, workflow_last_success_at
                       FROM issue_repository_states
                       WHERE connection_id = ? AND repository_id = ?""",
                    (batch.connection_id, batch.repository_id),
                ).fetchone()
                issue_last_success = (
                    _timestamp(batch.attempted_at)
                    if batch.issues_complete
                    else prior_state["issue_last_success_at"] if prior_state else None
                )
                observed_task_ids: set[str] = set()
                unknown_workflow = repo.workflow_kind is None
                unknown_assignee = False
                data_changed = False
                for fact in batch.facts:
                    if fact.source_state == "closed":
                        database.execute(
                            """DELETE FROM task_records WHERE id IN (
                                   SELECT id FROM task_records
                                   WHERE instance_id = ? AND namespace = 'issues' AND external_id = ?
                               )""",
                            (scope["instance_id"], fact.external_id),
                        )
                        data_changed = True
                        continue
                    previous_workflow = database.execute(
                        """SELECT workflow_value, workflow_status FROM issue_facts
                           WHERE instance_id = ? AND external_issue_id = ?""",
                        (scope["instance_id"], fact.external_id),
                    ).fetchone()
                    workflow_value = (
                        fact.workflow_value
                        if fact.workflow_observed
                        else previous_workflow["workflow_value"]
                        if previous_workflow is not None
                        else None
                    )
                    mapped_status = (
                        mappings.get(workflow_value)
                        if repo.workflow_kind is not None
                        else None
                    )
                    if (
                        not fact.workflow_observed
                        and previous_workflow is not None
                        and previous_workflow["workflow_status"] is not None
                    ):
                        mapped_status = TaskStatus(previous_workflow["workflow_status"])
                    if workflow_value is None or mapped_status is None:
                        unknown_workflow = True
                    if mapped_status in (TaskStatus.DONE, TaskStatus.CANCELED):
                        data_changed = True
                        task_row = database.execute(
                            """SELECT id FROM task_records
                               WHERE instance_id = ? AND namespace = 'issues' AND external_id = ?""",
                            (scope["instance_id"], fact.external_id),
                        ).fetchone()
                        if task_row is not None:
                            database.execute(
                                "DELETE FROM task_records WHERE id = ?", (task_row["id"],)
                            )
                        continue
                    if fact.assignees is None:
                        unknown_assignee = True
                        task_row = database.execute(
                            """SELECT id FROM task_records
                               WHERE instance_id = ? AND namespace = 'issues' AND external_id = ?""",
                            (scope["instance_id"], fact.external_id),
                        ).fetchone()
                        if task_row is None:
                            continue
                        task_id = task_row["id"]
                        stored_fact = database.execute(
                            "SELECT assignees_known FROM issue_facts WHERE task_id = ?",
                            (task_row["id"],),
                        ).fetchone()
                        if stored_fact is None:
                            continue
                        if stored_fact["assignees_known"]:
                            data_changed = True
                        database.execute(
                            "UPDATE issue_facts SET assignees_known = 0 WHERE task_id = ?",
                            (task_id,),
                        )
                    else:
                        eligible = issue_assignment_eligible(fact.assignees, principal_ids)
                        if eligible is not True:
                            data_changed = True
                            task_row = database.execute(
                                """SELECT id FROM task_records
                                   WHERE instance_id = ? AND namespace = 'issues' AND external_id = ?""",
                                (scope["instance_id"], fact.external_id),
                            ).fetchone()
                            if task_row is not None:
                                database.execute(
                                    "DELETE FROM task_records WHERE id = ?", (task_row["id"],)
                                )
                            continue
                        source_url = fact.source_url
                        if not issue_link_is_safe(
                            source_url,
                            provider=scope["provider"],
                            web_root=scope["web_root"],
                            repository_web_path=repo.web_path,
                            number=fact.number,
                        ):
                            source_url = None
                        task_source = SourceRef(
                            instance_id=scope["instance_id"],
                            resource_kind="task",
                            namespace="issues",
                            external_id=fact.external_id,
                            source_url=source_url,
                        )
                        task_id = entity_id(task_source)
                        status = mapped_status or TaskStatus.UNKNOWN
                        task = Task(
                            id=task_id,
                            source=task_source,
                            title=fact.title,
                            description=fact.description,
                            status=status,
                            source_status=workflow_value or fact.source_state,
                            deadline=DateValue(value=fact.deadline) if fact.deadline else None,
                            project_id=repo.project_id,
                            source_collection_ref=repo.id,
                            tags=list(fact.tags),
                            source_created_at=fact.source_created_at,
                            source_updated_at=fact.source_updated_at,
                        )
                        data_changed = _issue_task_data_changed(
                            database, task, fact, repo.id, mapped_status, workflow_value
                        ) or data_changed
                        _upsert_task(database, task, replace_body=True)
                        database.execute(
                            """INSERT INTO issue_facts (
                                task_id, instance_id, repository_id, external_issue_id, number,
                                source_state, workflow_value, workflow_status, assignees_known,
                                deadline, source_created_at, source_updated_at
                            ) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(instance_id, external_issue_id) DO UPDATE SET
                                task_id=excluded.task_id, repository_id=excluded.repository_id,
                                number=excluded.number, source_state='open',
                                workflow_value=excluded.workflow_value,
                                workflow_status=excluded.workflow_status,
                                assignees_known=excluded.assignees_known,
                                deadline=excluded.deadline,
                                source_created_at=excluded.source_created_at,
                                source_updated_at=excluded.source_updated_at""",
                            (
                                task_id,
                                scope["instance_id"],
                                repo.id,
                                fact.external_id,
                                fact.number,
                                workflow_value,
                                mapped_status.value if mapped_status else None,
                                int(fact.assignees is not None),
                                fact.deadline.isoformat() if fact.deadline else None,
                                _timestamp(fact.source_created_at),
                                _timestamp(fact.source_updated_at),
                            ),
                        )
                        database.execute(
                            "DELETE FROM issue_assignees WHERE task_id = ?", (task_id,)
                        )
                        database.executemany(
                            """INSERT INTO issue_assignees
                               (task_id, external_id, login, display_name) VALUES (?, ?, ?, ?)""",
                            [
                                (
                                    task_id,
                                    assignee.external_id,
                                    assignee.login,
                                    assignee.display_name,
                                )
                                for assignee in fact.assignees
                            ],
                        )
                        database.execute(
                            """DELETE FROM issue_observations
                               WHERE task_id = ? AND repository_id <> ?""",
                            (task_id, repo.id),
                        )
                    observed_task_ids.add(task_id)
                    observation = IssueObservation(
                        task_id=task_id,
                        connection_id=batch.connection_id,
                        repository_id=batch.repository_id,
                        observed_at=batch.attempted_at,
                        configuration_generation=batch.configuration_generation,
                        identity_generation=batch.identity_generation,
                        data_generation=batch.data_generation,
                        connection_generation=batch.connection_generation,
                        selection_generation=batch.selection_generation,
                        repository_revision=batch.repository_revision,
                    )
                    database.execute(
                        """INSERT INTO issue_observations (
                            task_id, connection_id, repository_id, observed_at,
                            configuration_generation, identity_generation, data_generation,
                            connection_generation, selection_generation, repository_revision
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(task_id, connection_id, repository_id) DO UPDATE SET
                            observed_at=excluded.observed_at,
                            configuration_generation=excluded.configuration_generation,
                            identity_generation=excluded.identity_generation,
                            data_generation=excluded.data_generation,
                            connection_generation=excluded.connection_generation,
                            selection_generation=excluded.selection_generation,
                            repository_revision=excluded.repository_revision""",
                        (
                            observation.task_id,
                            observation.connection_id,
                            observation.repository_id,
                            _timestamp(observation.observed_at),
                            observation.configuration_generation,
                            observation.identity_generation,
                            observation.data_generation,
                            observation.connection_generation,
                            observation.selection_generation,
                            observation.repository_revision,
                        ),
                    )
                if batch.issues_complete:
                    existing_observations = database.execute(
                        """SELECT task_id FROM issue_observations
                           WHERE connection_id = ? AND repository_id = ?""",
                        (batch.connection_id, batch.repository_id),
                    ).fetchall()
                    for row in existing_observations:
                        if row["task_id"] not in observed_task_ids:
                            database.execute(
                                """DELETE FROM issue_observations
                                   WHERE task_id = ? AND connection_id = ? AND repository_id = ?""",
                                (row["task_id"], batch.connection_id, batch.repository_id),
                            )
                data_changed = _purge_uncovered_issue_tasks(
                    database, scope["instance_id"]
                ) or data_changed
                effective_workflow_complete = (
                    batch.workflow_complete
                    and repo.workflow_kind is not None
                    and not unknown_workflow
                )
                workflow_error = batch.workflow_error_code
                if repo.workflow_kind is None:
                    workflow_error = "workflow_unconfigured"
                elif unknown_workflow:
                    workflow_error = "workflow_unmapped"
                workflow_phase = (
                    "ready"
                    if effective_workflow_complete
                    else "error"
                    if workflow_error
                    else "pending"
                )
                final_data_generation = batch.data_generation + int(data_changed)
                generation_update = database.execute(
                    """UPDATE provider_instances SET data_generation = ?
                       WHERE id = ? AND data_generation = ?""",
                    (final_data_generation, scope["instance_id"], batch.data_generation),
                )
                if generation_update.rowcount != 1:
                    database.execute("ROLLBACK")
                    return False
                database.execute(
                    """UPDATE issue_observations SET data_generation = ?
                       WHERE connection_id = ? AND repository_id = ?
                         AND selection_generation = ?""",
                    (
                        final_data_generation,
                        batch.connection_id,
                        batch.repository_id,
                        batch.selection_generation,
                    ),
                )
                workflow_last_success = (
                    _timestamp(batch.attempted_at)
                    if effective_workflow_complete
                    else prior_state["workflow_last_success_at"] if prior_state else None
                )
                database.execute(
                    """INSERT INTO issue_repository_states (
                        connection_id, repository_id, issue_phase, workflow_phase,
                        issue_last_attempt_at, issue_last_success_at,
                        workflow_last_attempt_at, workflow_last_success_at,
                        issues_complete, workflow_complete, eligibility_complete,
                        issue_error_code, workflow_error_code, retry_after_at,
                        configuration_generation, identity_generation, data_generation,
                        connection_generation, selection_generation, repository_revision
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(connection_id, repository_id) DO UPDATE SET
                        issue_phase=excluded.issue_phase, workflow_phase=excluded.workflow_phase,
                        issue_last_attempt_at=excluded.issue_last_attempt_at,
                        issue_last_success_at=excluded.issue_last_success_at,
                        workflow_last_attempt_at=excluded.workflow_last_attempt_at,
                        workflow_last_success_at=excluded.workflow_last_success_at,
                        issues_complete=excluded.issues_complete,
                        workflow_complete=excluded.workflow_complete,
                        eligibility_complete=excluded.eligibility_complete,
                        issue_error_code=excluded.issue_error_code,
                        retry_after_at=excluded.retry_after_at,
                        workflow_error_code=excluded.workflow_error_code,
                        configuration_generation=excluded.configuration_generation,
                        identity_generation=excluded.identity_generation,
                        data_generation=excluded.data_generation,
                        connection_generation=excluded.connection_generation,
                        selection_generation=excluded.selection_generation,
                        repository_revision=excluded.repository_revision""",
                    (
                        batch.connection_id,
                        batch.repository_id,
                        "ready" if batch.issues_complete else "error" if batch.issue_error_code else "pending",
                        workflow_phase,
                        _timestamp(batch.attempted_at),
                        issue_last_success,
                        _timestamp(batch.attempted_at),
                        workflow_last_success,
                        int(batch.issues_complete),
                        int(effective_workflow_complete),
                        int(batch.eligibility_complete and not unknown_assignee),
                        batch.issue_error_code,
                        workflow_error,
                        _timestamp(batch.retry_after_at),
                        batch.configuration_generation,
                        batch.identity_generation,
                        final_data_generation,
                        batch.connection_generation,
                        batch.selection_generation,
                        batch.repository_revision,
                    ),
                )
                if batch.retry_after_at is not None:
                    database.execute(
                        """INSERT INTO issue_api_budgets
                           (instance_id, principal_id, retry_after_at) VALUES (?, ?, ?)
                           ON CONFLICT(instance_id, principal_id) DO UPDATE SET
                               retry_after_at = CASE
                                   WHEN excluded.retry_after_at > issue_api_budgets.retry_after_at
                                   THEN excluded.retry_after_at
                                   ELSE issue_api_budgets.retry_after_at
                               END""",
                        (
                            scope["instance_id"],
                            scope["principal_id"],
                            _timestamp(batch.retry_after_at),
                        ),
                    )
                commit_update = database.execute(
                    """UPDATE issue_repositories
                       SET commit_generation = commit_generation + 1
                       WHERE id = ? AND commit_generation = ?""",
                    (batch.repository_id, batch.commit_generation),
                )
                if commit_update.rowcount != 1:
                    database.execute("ROLLBACK")
                    return False

                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return True

    def write_projects(self, projects: Sequence[Project]) -> None:
        values = [Project.model_validate(project) for project in projects]
        if not values:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for project in values:
                    connection.execute(
                        """INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            name=excluded.name, display_color=excluded.display_color""",
                        (project.id, project.name, project.display_color),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def write_tasks(
        self, tasks: Sequence[Task], source_states: Sequence[SourceState]
    ) -> None:
        values = [Task.model_validate(task) for task in tasks]
        if any(task.source.account_id is None or task.source.instance_id is not None for task in values):
            raise ValueError("generic task writes require account-owned sources")
        required_scopes = {(task.source.account_id, _record_scope(task)) for task in values}
        states = _validate_states(source_states, "tasks", required_scopes)
        if not values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for task in values:
                    _upsert_task(connection, task, replace_body=False)
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def reconcile_tasks(
        self,
        tasks: Sequence[Task],
        projects: Sequence[Project],
        project_mappings: Sequence[TaskProjectMapping],
        source_states: Sequence[SourceState],
        *,
        account_id: str,
        namespace: str,
        scope: str,
        complete: bool,
        tasknotes_integration_id: str | None = None,
        tasknotes_revision: int | None = None,
        require_current_tasknotes_scope: bool = False,
    ) -> bool:
        """Write one task-source reconciliation; return False if the scope was deselected."""
        task_values = [Task.model_validate(value) for value in tasks]
        project_values = [Project.model_validate(value) for value in projects]
        if any(task.source.account_id is None or task.source.instance_id is not None for task in task_values):
            raise ValueError("generic task reconciliation requires account-owned sources")
        mapping_values = [TaskProjectMapping.model_validate(value) for value in project_mappings]
        states = _validate_states(source_states, "tasks", {(account_id, scope)})
        if len(states) != 1 or (states[0].account_id, states[0].scope) != (account_id, scope):
            raise ValueError("task reconciliation requires exactly one matching source state")
        if complete:
            if states[0].phase != SourcePhase.READY or states[0].last_success_at is None:
                raise ValueError("complete task reconciliation requires a successful source state")
            if any(
                task.source.account_id != account_id
                or task.source.namespace != namespace
                or _record_scope(task) != scope
                for task in task_values
            ):
                raise ValueError("task records must belong to the reconciled source scope")
            if len({task.source.external_id for task in task_values}) != len(task_values):
                raise ValueError("duplicate task identity in complete source scope")
            if any(
                mapping.account_id != account_id or mapping.namespace != namespace
                for mapping in mapping_values
            ):
                raise ValueError("project mappings must belong to the reconciled source")
        elif task_values or project_values or mapping_values:
            raise ValueError("incomplete task reads cannot write source records")
        elif states[0].phase == SourcePhase.READY:
            raise ValueError("incomplete task reads cannot advance source success")

        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if require_current_tasknotes_scope and (
                    tasknotes_integration_id is None
                    or tasknotes_revision is None
                    or not _tasknotes_scope_is_current(
                        connection,
                        tasknotes_integration_id,
                        account_id,
                        scope,
                        tasknotes_revision,
                        namespace,
                    )
                ):
                    connection.execute("ROLLBACK")
                    return False
                if not complete:
                    previous = connection.execute(
                        """SELECT * FROM source_states
                           WHERE connection_id = ? AND capability = 'tasks' AND scope = ?""",
                        (states[0].connection_id, scope),
                    ).fetchone()
                    if previous is not None:
                        previous_state = _state(previous)
                        states = [
                            states[0].model_copy(
                                update={
                                    "last_success_at": previous_state.last_success_at,
                                    "covered_window": previous_state.covered_window,
                                    "stale": states[0].stale or previous_state.last_success_at is not None,
                                }
                            )
                        ]
                    _upsert_states(connection, states)
                else:
                    for project in project_values:
                        connection.execute(
                            """INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)
                               ON CONFLICT(id) DO UPDATE SET
                                   name=excluded.name, display_color=excluded.display_color""",
                            (project.id, project.name, project.display_color),
                        )
                    connection.execute(
                        "DELETE FROM task_project_mappings WHERE account_id = ? AND namespace = ?",
                        (account_id, namespace),
                    )
                    connection.executemany(
                        """INSERT INTO task_project_mappings
                           (account_id, namespace, external_ref, project_id)
                           VALUES (?, ?, ?, ?)""",
                        [
                            (mapping.account_id, mapping.namespace, mapping.external_ref, mapping.project_id)
                            for mapping in mapping_values
                        ],
                    )
                    for task in task_values:
                        _upsert_task(connection, task, replace_body=True)
                    ids = [task.id for task in task_values]
                    scope_sql = "COALESCE(source_collection_ref, namespace) = ?"
                    if ids:
                        placeholders = ",".join("?" for _ in ids)
                        connection.execute(
                            f"""DELETE FROM task_records WHERE account_id = ? AND {scope_sql}
                                AND id NOT IN ({placeholders})""",
                            (account_id, scope, *ids),
                        )
                    else:
                        connection.execute(
                            f"DELETE FROM task_records WHERE account_id = ? AND {scope_sql}",
                            (account_id, scope),
                        )
                    _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return True

    def write_calendars(
        self,
        calendars: Sequence[Calendar],
        events: Sequence[CalendarEvent],
        source_states: Sequence[SourceState],
    ) -> None:
        calendar_values = [Calendar.model_validate(value) for value in calendars]
        event_values = [CalendarEvent.model_validate(value) for value in events]
        required_scopes = {
            (record.source.account_id, _record_scope(record))
            for record in (*calendar_values, *event_values)
        }
        states = _validate_states(source_states, "calendars", required_scopes)
        if not calendar_values and not event_values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for calendar in calendar_values:
                    connection.execute(
                        """INSERT INTO calendars (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, name, timezone, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            name=excluded.name, timezone=excluded.timezone,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            calendar.id,
                            *_source_values(calendar.source),
                            calendar.name,
                            calendar.timezone,
                            _timestamp(calendar.source_updated_at),
                        ),
                    )
                for event in event_values:
                    timed = isinstance(event.span, TimedSpan)
                    calendar_row = connection.execute(
                        "SELECT account_id FROM calendars WHERE id = ?",
                        (event.calendar_id,),
                    ).fetchone()
                    if calendar_row is None or calendar_row["account_id"] != event.source.account_id:
                        raise ValueError("calendar event and calendar must share an account")
                    original_kind, original_value = _temporal_columns(event.original_start)
                    connection.execute(
                        """INSERT INTO calendar_events (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, calendar_id, title, span_kind, start_at,
                            end_at, source_timezone, start_date, end_date_exclusive,
                            status, busy, source_updated_at, description, location,
                            join_url, participation, series_id, original_start_kind,
                            original_start_value, equivalence_key
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            calendar_id=excluded.calendar_id, title=excluded.title,
                            span_kind=excluded.span_kind, start_at=excluded.start_at,
                            end_at=excluded.end_at, source_timezone=excluded.source_timezone,
                            start_date=excluded.start_date,
                            end_date_exclusive=excluded.end_date_exclusive,
                            status=excluded.status, busy=excluded.busy,
                            source_updated_at=excluded.source_updated_at,
                            description=excluded.description, location=excluded.location,
                            join_url=excluded.join_url, participation=excluded.participation,
                            series_id=excluded.series_id,
                            original_start_kind=excluded.original_start_kind,
                            original_start_value=excluded.original_start_value,
                            equivalence_key=excluded.equivalence_key""",
                        (
                            event.id,
                            *_source_values(event.source),
                            event.calendar_id,
                            event.title,
                            event.span.kind,
                            _timestamp(event.span.start_at) if timed else None,
                            _timestamp(event.span.end_at) if timed else None,
                            event.span.source_timezone if timed else None,
                            event.span.start_date.isoformat() if isinstance(event.span, AllDaySpan) else None,
                            event.span.end_date_exclusive.isoformat() if isinstance(event.span, AllDaySpan) else None,
                            event.status.value,
                            None if event.busy is None else int(event.busy),
                            _timestamp(event.source_updated_at),
                            event.description,
                            event.location,
                            event.join_url,
                            event.participation.value if event.participation else None,
                            event.series_id,
                            original_kind,
                            original_value,
                            event.equivalence_key,
                        ),
                    )
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def write_emails(
        self, messages: Sequence[EmailMessage], source_states: Sequence[SourceState]
    ) -> None:
        message_values = [EmailMessage.model_validate(value) for value in messages]
        required_scopes = {
            (message.source.account_id, _record_scope(message))
            for message in message_values
        }
        states = _validate_states(source_states, "emails", required_scopes)
        if not message_values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for message in message_values:
                    connection.execute(
                        """INSERT INTO email_messages (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, subject, sender_address, sender_display_name,
                            received_at, preview, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            subject=excluded.subject, sender_address=excluded.sender_address,
                            sender_display_name=excluded.sender_display_name,
                            received_at=excluded.received_at, preview=excluded.preview,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            message.id,
                            *_source_values(message.source),
                            message.subject,
                            message.sender.address if message.sender else None,
                            message.sender.display_name if message.sender else None,
                            _timestamp(message.received_at),
                            message.preview,
                            _timestamp(message.source_updated_at),
                        ),
                    )
                    connection.execute(
                        "DELETE FROM email_recipients WHERE message_id = ?",
                        (message.id,),
                    )
                    connection.executemany(
                        """INSERT INTO email_recipients
                            (message_id, position, address, display_name)
                            VALUES (?, ?, ?, ?)""",
                        [
                            (message.id, position, recipient.address, recipient.display_name)
                            for position, recipient in enumerate(message.recipients)
                        ],
                    )
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def _append_workspace_issues(
        self, connection: sqlite3.Connection, snapshot_at: datetime,
        tasks: list[WorkspaceTask], sources: list[WorkspaceSource], issues_enabled: bool,
        task_id: str | None = None,
    ) -> None:
        if issues_enabled:
            issue_rows = connection.execute(
                """SELECT t.id, t.title, t.deadline_kind, t.deadline_value, t.planned_for,
                          t.project_id, r.id AS workspace_repository_id,
                          COALESCE(f.workflow_status, 'unknown') AS workspace_status
                   FROM task_records t
                   JOIN issue_facts f ON f.task_id = t.id AND f.instance_id = t.instance_id
                   JOIN issue_repositories r ON r.id = f.repository_id AND r.instance_id = f.instance_id
                   JOIN provider_instances p ON p.id = f.instance_id
                   LEFT JOIN issue_workflow_mappings m
                     ON m.repository_id = r.id AND m.external_value = f.workflow_value
                   WHERE t.namespace = 'issues' AND f.source_state = 'open'
                     AND f.assignees_known = 1
                     AND COALESCE(m.task_status, f.workflow_status, 'unknown') NOT IN ('done', 'canceled')
                     AND (NOT EXISTS (SELECT 1 FROM issue_assignees ia WHERE ia.task_id = f.task_id)
                          OR EXISTS (
                            SELECT 1 FROM issue_assignees ia
                            JOIN issue_connections identity ON identity.identity_active = 1
                            JOIN source_accounts principal ON principal.id = identity.account_id
                            WHERE ia.task_id = f.task_id AND principal.instance_id = f.instance_id
                              AND principal.external_identity = ia.external_id))
                     AND EXISTS (
                       SELECT 1 FROM issue_observations o
                       JOIN issue_connection_repositories s
                         ON s.connection_id = o.connection_id AND s.repository_id = o.repository_id
                       JOIN issue_connections c ON c.id = o.connection_id
                       JOIN source_accounts a ON a.id = c.account_id
                       JOIN issue_repository_states st
                         ON st.connection_id = o.connection_id AND st.repository_id = o.repository_id
                       WHERE o.task_id = f.task_id AND o.repository_id = f.repository_id
                         AND s.enabled = 1 AND c.identity_active = 1
                         AND a.instance_id = f.instance_id AND p.verified_at IS NOT NULL
                         AND o.selection_generation = s.generation
                         AND o.repository_revision = r.configuration_revision
                         AND st.repository_revision = r.configuration_revision)
                     AND (? IS NULL OR t.id = ?)
                   ORDER BY t.id""", (task_id, task_id)
            ).fetchall()
            for row in issue_rows:
                tasks.append(WorkspaceTask(
                    id=row["id"], title=row["title"], status=row["workspace_status"],
                    deadline=_temporal_value(row["deadline_kind"], row["deadline_value"]),
                    planned_for=_date(row["planned_for"]), project_id=row["project_id"],
                    source_id=f"issue:{row['workspace_repository_id']}",
                ))
            if task_id is not None:
                return
            issue_states, _ = _issue_projection_state(connection, snapshot_at)
            for row in connection.execute(
                """SELECT DISTINCT r.id, r.path, p.provider, p.web_root
                   FROM issue_connection_repositories s
                   JOIN issue_connections c ON c.id = s.connection_id
                   JOIN source_accounts a ON a.id = c.account_id
                   JOIN provider_instances p ON p.id = a.instance_id
                   JOIN issue_repositories r ON r.id = s.repository_id AND r.instance_id = p.id
                   WHERE s.enabled = 1 AND c.identity_active = 1 AND p.verified_at IS NOT NULL
                   ORDER BY r.id"""
            ):
                source_id = f"issue:{row['id']}"
                current_states = [state for state in issue_states if state.scope == row["id"]]
                unknown_workflow = connection.execute(
                    """SELECT 1 FROM issue_facts f
                       JOIN issue_observations o ON o.task_id = f.task_id AND o.repository_id = f.repository_id
                       JOIN issue_connection_repositories s ON s.connection_id = o.connection_id
                           AND s.repository_id = o.repository_id
                       JOIN issue_connections c ON c.id = o.connection_id
                       WHERE f.repository_id = ? AND f.source_state = 'open'
                         AND f.workflow_status IS NULL AND s.enabled = 1 AND c.identity_active = 1
                       LIMIT 1""", (row["id"],),
                ).fetchone() is not None
                sources.append(WorkspaceSource(
                    id=source_id, label=f"{row['provider']} · {row['web_root']} · {row['path']}",
                    states=current_states, availability=_availability(current_states),
                    count_incomplete=unknown_workflow or any(task.source_id == source_id and task.status == TaskStatus.UNKNOWN for task in tasks),
                ))

    def read_task_workspace(
        self, snapshot_at: datetime, timezone: str | None, *, issues_enabled: bool = False
    ) -> TaskWorkspace:
        connection = self._connect(create=False)
        try:
            connection.execute("BEGIN")
            if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                raise sqlite3.DatabaseError("database schema is not current")
            states = [
                _task_state_freshness(_state(row), snapshot_at)
                for row in connection.execute(
                    "SELECT * FROM source_states WHERE capability = 'tasks' ORDER BY connection_id"
                )
            ]
            sources: list[WorkspaceSource] = []
            tasks: list[WorkspaceTask] = []
            for row in connection.execute(
                "SELECT integration_id, configuration_json, scope_id FROM tasknotes_sources ORDER BY integration_id"
            ):
                config = TaskNotesConfiguration.model_validate_json(row["configuration_json"])
                if config.source_key is None:
                    continue
                source_id = f"tasknotes:{row['integration_id']}"
                current_states = [
                    state for state in states
                    if state.account_id == config.source_key and state.scope == row["scope_id"]
                    and (not config.enabled or state.phase != SourcePhase.DISABLED)
                ]
                source_tasks = [
                    WorkspaceTask(
                        id=item["id"], title=item["title"], status=item["status"],
                        deadline=_temporal_value(item["deadline_kind"], item["deadline_value"]),
                        planned_for=_date(item["planned_for"]),
                        project_id=item["project_id"], source_id=source_id,
                    )
                    for item in connection.execute(
                        """SELECT id, title, status, deadline_kind, deadline_value, planned_for, project_id
                           FROM task_records WHERE account_id = ?
                           AND instance_id IS NULL AND COALESCE(source_collection_ref, namespace) = ?
                           ORDER BY id""",
                        (config.source_key, row["scope_id"]),
                    )
                ] if current_states and config.enabled else []
                tasks.extend(source_tasks)
                sources.append(WorkspaceSource(
                    id=source_id, label=config.display_name or f"TaskNotes · {row['integration_id']}",
                    states=current_states,
                    availability=(
                        Availability.DISABLED if not config.enabled else
                        _availability(current_states) if current_states else Availability.PENDING
                    ),
                    count_incomplete=any(task.status == TaskStatus.UNKNOWN for task in source_tasks),
                ))
            for row in connection.execute(
                """SELECT l.list_id, l.name, p.account_id
                   FROM reminders_lists l CROSS JOIN reminders_pairing p
                   WHERE l.selected = 1 ORDER BY l.name, l.list_id"""
            ):
                source_id = f"apple_reminders:{row['list_id']}"
                current_states = [
                    state for state in states
                    if state.connection_id == "apple_reminders"
                    and state.account_id == row["account_id"] and state.scope == row["list_id"]
                    and state.phase != SourcePhase.DISABLED
                ]
                if current_states:
                    tasks.extend(
                        WorkspaceTask(
                            id=item["id"], title=item["title"], status=item["status"],
                            deadline=_task_deadline_from_row(item), planned_for=_date(item["planned_for"]),
                            project_id=item["project_id"], source_id=source_id,
                        )
                        for item in connection.execute(
                            """SELECT id, title, status, deadline_kind, deadline_value,
                                      deadline_floating, planned_for, project_id
                               FROM task_records WHERE account_id = ? AND namespace = 'apple_reminders'
                               AND source_collection_ref = ? ORDER BY id""",
                            (row["account_id"], row["list_id"]),
                        )
                    )
                sources.append(WorkspaceSource(
                    id=source_id, label=f"Apple Reminders · {row['name']}", states=current_states,
                    availability=_availability(current_states) if current_states else Availability.PENDING,
                    count_incomplete=False,
                ))
            self._append_workspace_issues(connection, snapshot_at, tasks, sources, issues_enabled)
            windows = {
                row["task_id"]: WorkWindow(start_date=row["start_date"], end_date=row["end_date"])
                for row in connection.execute("SELECT task_id, start_date, end_date FROM task_work_windows")
            }
            tasks = [task.model_copy(update={"work_window": windows.get(task.id)}) for task in tasks]
            project_ids = sorted({task.project_id for task in tasks if task.project_id is not None})
            projects = []
            if project_ids:
                placeholders = ",".join("?" for _ in project_ids)
                projects = [Project(**dict(row)) for row in connection.execute(
                    f"SELECT id, name, display_color FROM projects WHERE id IN ({placeholders}) ORDER BY id",
                    project_ids,
                )]
            source_availability = [
                source.availability for source in sources if source.availability != Availability.DISABLED
            ]
            if not sources:
                availability = Availability.NOT_CONFIGURED
            elif not source_availability:
                availability = Availability.DISABLED
            elif all(value == Availability.READY for value in source_availability):
                availability = Availability.READY
            elif any(value in (Availability.READY, Availability.PARTIAL) for value in source_availability):
                availability = Availability.PARTIAL
            elif any(value == Availability.UNAVAILABLE for value in source_availability):
                availability = Availability.UNAVAILABLE
            else:
                availability = Availability.PENDING
            connection.execute("COMMIT")
            return TaskWorkspace(snapshot_at=snapshot_at, timezone=timezone, tasks=tasks,
                                 projects=projects, sources=sources, availability=availability)
        except (ValidationError, ValueError, TypeError, KeyError):
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise sqlite3.DatabaseError("stored task workspace data is invalid") from None
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def write_task_work_window(
        self, task_id: str, window: WorkWindow | None, *, issues_enabled: bool = False
    ) -> None:
        with closing(self._connect(create=False)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT account_id, instance_id, namespace, COALESCE(source_collection_ref, namespace) AS scope, status FROM task_records WHERE id = ?",
                    (task_id,),
                ).fetchone()
                visible = False
                if row is not None and row["namespace"] == "apple_reminders" and row["instance_id"] is None:
                    visible = connection.execute(
                        """SELECT 1 FROM reminders_pairing p
                           JOIN reminders_lists l ON l.list_id = ? AND l.selected = 1
                           JOIN source_states s ON s.account_id = p.account_id AND s.scope = l.list_id
                           WHERE p.account_id = ? AND s.connection_id = 'apple_reminders'
                           AND s.capability = 'tasks' AND s.phase != 'disabled'""",
                        (row["scope"], row["account_id"]),
                    ).fetchone() is not None
                elif row is not None and row["instance_id"] is None:
                    for source in connection.execute("SELECT configuration_json, scope_id FROM tasknotes_sources"):
                        config = TaskNotesConfiguration.model_validate_json(source["configuration_json"])
                        if config.enabled and config.source_key == row["account_id"] and source["scope_id"] == row["scope"]:
                            visible = connection.execute(
                                "SELECT 1 FROM source_states WHERE capability = 'tasks' AND account_id = ? AND scope = ? AND phase != 'disabled' LIMIT 1",
                                (row["account_id"], row["scope"]),
                            ).fetchone() is not None
                            if visible:
                                break
                elif row is not None and issues_enabled:
                    tasks: list[WorkspaceTask] = []
                    self._append_workspace_issues(connection, datetime.now(UTC), tasks, [], True, task_id)
                    visible = bool(tasks)
                if not visible:
                    raise LookupError("task_not_visible")
                if window is not None and row["instance_id"] is None and row["status"] in ("done", "canceled"):
                    raise PermissionError("task_terminal")
                if window is None:
                    connection.execute("DELETE FROM task_work_windows WHERE task_id = ?", (task_id,))
                else:
                    connection.execute(
                        """INSERT INTO task_work_windows (task_id, start_date, end_date) VALUES (?, ?, ?)
                           ON CONFLICT(task_id) DO UPDATE SET start_date = excluded.start_date, end_date = excluded.end_date""",
                        (task_id, window.start_date.isoformat(), window.end_date.isoformat()),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def read_snapshot(self, snapshot_at: datetime) -> SQLiteSnapshot:
        connection = self._connect(create=False)
        try:
            connection.execute("BEGIN")
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version != SCHEMA_VERSION:
                raise sqlite3.DatabaseError("database schema is not current")
            account_tasks = _read_tasks(connection, account_owned_only=True)
            calendars = _read_calendars(connection)
            events = _read_events(connection)
            calendar_accounts = {
                calendar.id: calendar.source.account_id for calendar in calendars
            }
            if any(
                calendar_accounts.get(event.calendar_id) != event.source.account_id
                for event in events
            ):
                raise ValueError("stored calendar event and calendar must share an account")
            emails = _read_emails(connection)
            captured = snapshot_at.astimezone(UTC)
            all_states = []
            for row in connection.execute(
                "SELECT * FROM source_states ORDER BY capability, account_id, scope, connection_id"
            ).fetchall():
                state = _state(row)
                if state.capability == "tasks":
                    state = _task_state_freshness(state, snapshot_at)
                dynamically_stale = (
                    state.capability == "calendars"
                    and state.last_success_at is not None
                    and captured - state.last_success_at.astimezone(UTC) > timedelta(seconds=300)
                )
                if dynamically_stale:
                    state = state.model_copy(update={"stale": True})
                all_states.append(state)
            tasknotes_states = [
                state for state in all_states if state.capability == "tasks"
            ]
            issue_states, issue_coverage = _issue_projection_state(connection, snapshot_at)
            task_states = tasknotes_states + issue_states
            calendar_states = [
                state for state in all_states if state.capability == "calendars"
            ]
            email_states = [state for state in all_states if state.capability == "emails"]
            task_scopes = _active_scopes(tasknotes_states)
            calendar_scopes = _active_scopes(calendar_states)
            email_scopes = _active_scopes(email_states)
            account_tasks = [
                task
                for task in account_tasks
                if (task.source.account_id, _record_scope(task)) in task_scopes
            ]
            active_task_project_ids = {
                task.project_id
                for task in account_tasks
                if task.project_id is not None
                and task.status not in (TaskStatus.DONE, TaskStatus.CANCELED)
            }
            active_task_project_ids.update(_read_active_issue_project_ids(connection))
            issue_tasks = _read_brief_issue_tasks(connection)
            tasks = account_tasks + issue_tasks
            calendars = [
                calendar
                for calendar in calendars
                if (calendar.source.account_id, calendar.id) in calendar_scopes
            ]
            events = [
                event
                for event in events
                if (event.source.account_id, event.calendar_id) in calendar_scopes
            ]
            emails = [
                message
                for message in emails
                if (message.source.account_id, message.source.namespace) in email_scopes
            ]
            referenced_projects = sorted(
                {task.project_id for task in tasks if task.project_id is not None}
                | active_task_project_ids
            )
            projects: list[Project] = []
            if referenced_projects:
                placeholders = ",".join("?" for _ in referenced_projects)
                project_rows = connection.execute(
                    f"SELECT id, name, display_color FROM projects WHERE id IN ({placeholders}) ORDER BY id",
                    referenced_projects,
                ).fetchall()
                projects = [Project(**dict(row)) for row in project_rows]
            settings_row = connection.execute(
                "SELECT * FROM calendar_rule_settings WHERE id = 1"
            ).fetchone()
            calendar_rules = CalendarRuleSettings(
                busy_rule_enabled=bool(settings_row["busy_rule_enabled"]),
                busy_markers=tuple(json.loads(settings_row["busy_markers_json"])),
                calendar_scope=tuple(json.loads(settings_row["calendar_scope_json"])),
            ) if settings_row else CalendarRuleSettings()
            calendar_selections = tuple(
                CalendarSourceSelection(
                    account_id=row["account_id"],
                    calendar_external_id=row["calendar_external_id"],
                    selected=bool(row["selected"]),
                    participating=bool(row["participating"]),
                )
                for row in connection.execute(
                    "SELECT * FROM calendar_selections ORDER BY account_id, calendar_external_id"
                ).fetchall()
            )
            calendar_preferences = tuple(
                CalendarRelevanceDecision(
                    event_id=row["identity"],
                    scope=row["scope"],
                    choice=row["relevance"],
                )
                for row in connection.execute(
                    "SELECT * FROM calendar_preferences ORDER BY identity, scope"
                ).fetchall()
            )
            calendar_relationships = tuple(
                CalendarRelationshipDecision(
                    left_id=row["left_identity"],
                    right_id=row["right_identity"],
                    scope=row["scope"],
                    kind=row["kind"],
                    accepted=bool(row["accepted"]),
                )
                for row in connection.execute(
                    """SELECT * FROM calendar_relationship_decisions
                       ORDER BY left_identity, right_identity, scope, kind"""
                ).fetchall()
            )
            calendar_tombstones = frozenset(
                row["event_id"]
                for row in connection.execute(
                    "SELECT event_id FROM calendar_tombstones WHERE observed_at >= ?",
                    ((captured - timedelta(days=90)).isoformat(),),
                ).fetchall()
            )
            calendar_relationship_observations = tuple(
                (row["block_event_id"], row["event_event_id"], row["observed_at"])
                for row in connection.execute(
                    """SELECT block_event_id, event_event_id, observed_at
                       FROM calendar_relationship_observations WHERE observed_at >= ?
                       ORDER BY observed_at DESC""",
                    ((captured - timedelta(days=90)).isoformat(),),
                ).fetchall()
            )
            connection.execute("COMMIT")
        except (ValidationError, ValueError, TypeError, KeyError):
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise sqlite3.DatabaseError("stored canonical data is invalid") from None
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

        return SQLiteSnapshot(
            tasks=DomainSnapshot(
                items=tasks,
                source_states=task_states,
                availability=_availability(task_states),
                snapshot_at=snapshot_at,
            ),
            calendars=DomainSnapshot(
                items=calendars,
                source_states=calendar_states,
                availability=_availability(calendar_states),
                snapshot_at=snapshot_at,
            ),
            events=DomainSnapshot(
                items=events,
                source_states=calendar_states,
                availability=_availability(calendar_states),
                snapshot_at=snapshot_at,
            ),
            emails=DomainSnapshot(
                items=emails,
                source_states=email_states,
                availability=_availability(email_states),
                snapshot_at=snapshot_at,
            ),
            projects=tuple(projects),
            active_task_project_ids=tuple(sorted(active_task_project_ids)),
            calendar_rules=calendar_rules,
            calendar_selections=calendar_selections,
            calendar_preferences=calendar_preferences,
            calendar_relationships=calendar_relationships,
            calendar_tombstones=calendar_tombstones,
            calendar_relationship_observations=calendar_relationship_observations,
            issue_coverage=issue_coverage,
        )


    def tasknotes_configurations(self) -> tuple[StoredTaskNotesConfiguration, ...]:
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                rows = connection.execute(
                    """SELECT integration_id, configuration_json, scope_id,
                              revision, preset_version, updated_at
                       FROM tasknotes_sources ORDER BY created_at, integration_id"""
                ).fetchall()
                values = tuple(
                    _stored_tasknotes_configuration(connection, row) for row in rows
                )
                connection.execute("COMMIT")
                return values
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def tasknotes_configuration(
        self, integration_id: str
    ) -> StoredTaskNotesConfiguration | None:
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    """SELECT integration_id, configuration_json, scope_id,
                              revision, preset_version, updated_at
                       FROM tasknotes_sources WHERE integration_id = ?""",
                    (integration_id,),
                ).fetchone()
                value = (
                    _stored_tasknotes_configuration(connection, row)
                    if row is not None
                    else None
                )
                connection.execute("COMMIT")
                return value
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def create_tasknotes_configuration(
        self,
        integration_id: str,
        configuration: TaskNotesConfiguration,
        *,
        preset_version: str,
        updated_at: datetime | None = None,
    ) -> StoredTaskNotesConfiguration:
        value = TaskNotesConfiguration.model_validate(configuration)
        if value.source_key is None or value.task_root is None:
            raise ValueError("new TaskNotes sources require an identity and task root")
        captured_at = (updated_at or datetime.now(UTC)).astimezone(UTC)
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                count = connection.execute(
                    "SELECT COUNT(*) FROM tasknotes_sources"
                ).fetchone()[0]
                if count >= 8:
                    raise TaskNotesSourceLimitReached
                _validate_tasknotes_roots(connection, value)
                scope_id = _tasknotes_scope_id(value)
                namespace = _tasknotes_namespace(connection, integration_id, scope_id)
                timestamp = _timestamp(captured_at)
                connection.execute(
                    """INSERT INTO tasknotes_sources
                       (integration_id, configuration_json, scope_id, revision,
                        preset_version, created_at, updated_at)
                       VALUES (?, ?, ?, 1, ?, ?, ?)""",
                    (
                        integration_id,
                        value.model_dump_json(),
                        scope_id,
                        preset_version,
                        timestamp,
                        timestamp,
                    ),
                )
                _upsert_states(
                    connection,
                    [_tasknotes_pending_state(value, scope_id, None, disabled=not value.enabled)],
                )
                connection.execute("COMMIT")
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
        return StoredTaskNotesConfiguration(
            integration_id=integration_id,
            configuration=value,
            scope_id=scope_id,
            namespace=namespace,
            revision=1,
            preset_version=preset_version,
            updated_at=captured_at,
        )

    def save_tasknotes_configuration(
        self,
        integration_id: str,
        configuration: TaskNotesConfiguration,
        *,
        expected_revision: int,
        preset_version: str,
        updated_at: datetime | None = None,
    ) -> StoredTaskNotesConfiguration:
        value = TaskNotesConfiguration.model_validate(configuration)
        captured_at = (updated_at or datetime.now(UTC)).astimezone(UTC)
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                previous = connection.execute(
                    """SELECT integration_id, configuration_json, scope_id,
                              revision, preset_version, updated_at
                       FROM tasknotes_sources WHERE integration_id = ?""",
                    (integration_id,),
                ).fetchone()
                if previous is None:
                    raise KeyError(integration_id)
                if previous["revision"] != expected_revision:
                    raise TaskNotesRevisionConflict
                old_config = TaskNotesConfiguration.model_validate_json(
                    previous["configuration_json"]
                )
                if value.source_key != old_config.source_key:
                    raise ValueError("TaskNotes source identity is immutable")
                _validate_tasknotes_roots(
                    connection, value, exclude_integration_id=integration_id
                )
                scope_id = (
                    previous["scope_id"]
                    if _tasknotes_selection(old_config) == _tasknotes_selection(value)
                    else _tasknotes_scope_id(value)
                )
                namespace = _tasknotes_namespace(connection, integration_id, scope_id)
                account_id = value.source_key or "tasknotes"
                if scope_id != previous["scope_id"] or (
                    old_config.enabled and not value.enabled
                ):
                    connection.execute(
                        """UPDATE source_states SET phase = 'disabled', stale = 1,
                                  error_code = NULL
                           WHERE capability = 'tasks' AND account_id = ? AND scope = ?""",
                        (old_config.source_key, previous["scope_id"]),
                    )
                prior_state_row = connection.execute(
                    """SELECT * FROM source_states
                       WHERE connection_id = ? AND capability = 'tasks' AND scope = ?""",
                    (f"tasknotes:{account_id}", scope_id),
                ).fetchone()
                prior_state = _state(prior_state_row) if prior_state_row else None
                revision = previous["revision"] + 1
                timestamp = _timestamp(captured_at)
                connection.execute(
                    """UPDATE tasknotes_sources
                       SET configuration_json = ?, scope_id = ?, revision = ?,
                           preset_version = ?, updated_at = ?
                       WHERE integration_id = ?""",
                    (
                        value.model_dump_json(),
                        scope_id,
                        revision,
                        preset_version,
                        timestamp,
                        integration_id,
                    ),
                )
                _upsert_states(
                    connection,
                    [
                        _tasknotes_pending_state(
                            value, scope_id, prior_state, disabled=not value.enabled
                        )
                    ],
                )
                connection.execute("COMMIT")
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
        return StoredTaskNotesConfiguration(
            integration_id=integration_id,
            configuration=value,
            scope_id=scope_id,
            namespace=namespace,
            revision=revision,
            preset_version=preset_version,
            updated_at=captured_at,
        )

    def task_source_states(
        self,
        account_id: str,
        scope: str,
        snapshot_at: datetime,
    ) -> tuple[SourceState, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as connection:
            rows = connection.execute(
                """SELECT * FROM source_states
                   WHERE capability = 'tasks' AND account_id = ? AND scope = ?
                   ORDER BY connection_id""",
                (account_id, scope),
            ).fetchall()
        return tuple(
            _task_state_freshness(_state(row), snapshot_at)
            for row in rows
        )

    def read_task_detail(
        self,
        task_id: str,
        snapshot_at: datetime,
    ) -> TaskDetailSnapshot | None:
        connection = self._connect(create=False)
        try:
            connection.execute("BEGIN")
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version != SCHEMA_VERSION:
                raise sqlite3.DatabaseError("database schema is not current")
            row = connection.execute(
                "SELECT * FROM task_records WHERE id = ?", (task_id,)
            ).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            task = _task_from_row(row)
            issue: IssueProvenance | None = None
            if task.source.instance_id is None:
                state_rows = connection.execute(
                    """SELECT * FROM source_states
                       WHERE capability = 'tasks' AND account_id = ? AND scope = ?
                       ORDER BY connection_id""",
                    (task.source.account_id, _record_scope(task)),
                ).fetchall()
                source_states = [
                    _task_state_freshness(_state(state_row), snapshot_at)
                    for state_row in state_rows
                ]
                source_states = [
                    state for state in source_states if state.phase != SourcePhase.DISABLED
                ]
                if not source_states:
                    connection.execute("COMMIT")
                    return None
            else:
                fact = connection.execute(
                    """SELECT f.*, r.external_id AS repository_external_id,
                              r.path AS repository_path, r.web_path AS repository_web_path,
                              r.id AS repository_id, p.provider, p.web_root, p.data_generation,
                              p.configuration_generation, p.identity_generation,
                              r.configuration_revision
                       FROM issue_facts f
                       JOIN issue_repositories r ON r.id = f.repository_id
                       JOIN provider_instances p ON p.id = f.instance_id
                       WHERE f.task_id = ? AND f.instance_id = ?""",
                    (task_id, task.source.instance_id),
                ).fetchone()
                if fact is None:
                    connection.execute("COMMIT")
                    return None
                observation_rows = connection.execute(
                    """SELECT c.id AS connection_id, c.account_id, c.auth_state,
                              c.generation AS connection_generation,
                              s.generation AS selection_generation,
                              st.issue_phase, st.issue_last_attempt_at,
                              st.issue_last_success_at, st.workflow_last_success_at,
                              st.issues_complete, st.workflow_complete, st.issue_error_code,
                              st.eligibility_complete,
                              st.configuration_generation AS state_configuration_generation,
                              st.identity_generation AS state_identity_generation,
                              st.data_generation AS state_data_generation,
                              st.connection_generation AS state_connection_generation,
                              st.selection_generation AS state_selection_generation,
                              st.repository_revision AS state_repository_revision
                       FROM issue_observations o
                       JOIN issue_connection_repositories s
                         ON s.connection_id = o.connection_id AND s.repository_id = o.repository_id
                       JOIN issue_connections c ON c.id = o.connection_id
                       LEFT JOIN issue_repository_states st
                         ON st.connection_id = o.connection_id AND st.repository_id = o.repository_id
                       WHERE o.task_id = ? AND o.repository_id = ?
                         AND s.enabled = 1 AND c.identity_active = 1
                       ORDER BY c.id""",
                    (task_id, fact["repository_id"]),
                ).fetchall()
                source_states = []
                for observation in observation_rows:
                    issue_last_success = _parse_datetime(observation["issue_last_success_at"])
                    workflow_last_success = _parse_datetime(
                        observation["workflow_last_success_at"]
                    )
                    generations_current = (
                        observation["state_configuration_generation"]
                        == fact["configuration_generation"]
                        and observation["state_identity_generation"]
                        == fact["identity_generation"]
                        and observation["state_data_generation"] == fact["data_generation"]
                        and observation["state_connection_generation"]
                        == observation["connection_generation"]
                        and observation["state_selection_generation"]
                        == observation["selection_generation"]
                        and observation["state_repository_revision"]
                        == fact["configuration_revision"]
                    )
                    issue_fresh = (
                        issue_last_success is not None
                        and snapshot_at - issue_last_success
                        < timedelta(seconds=ISSUE_FRESHNESS_SECONDS)
                    )
                    workflow_fresh = (
                        bool(observation["workflow_complete"])
                        and workflow_last_success is not None
                        and snapshot_at - workflow_last_success
                        < timedelta(seconds=ISSUE_FRESHNESS_SECONDS)
                    )
                    auth_ready = observation["auth_state"] == "connected"
                    state_stale = (
                        not generations_current
                        or not issue_fresh
                        or not workflow_fresh
                        or not auth_ready
                        or not bool(observation["issues_complete"])
                        or not bool(observation["workflow_complete"])
                        or not bool(observation["eligibility_complete"])
                    )
                    phase = (
                        observation["issue_phase"]
                        if observation["issue_phase"] is not None
                        else SourcePhase.PENDING.value
                    )
                    error_code = observation["issue_error_code"]
                    if not auth_ready:
                        phase = SourcePhase.ERROR.value
                        error_code = error_code or "authorization_required"
                    source_states.append(
                        SourceState(
                            connection_id=observation["connection_id"],
                            account_id=observation["account_id"],
                            capability="tasks",
                            scope=fact["repository_id"],
                            phase=phase,
                            last_attempt_at=_parse_datetime(
                                observation["issue_last_attempt_at"]
                            ),
                            last_success_at=issue_last_success,
                            stale=state_stale,
                            error_code=error_code,
                        )
                    )
                if not source_states:
                    connection.execute("COMMIT")
                    return None
                assignee_rows = connection.execute(
                    """SELECT external_id, login, display_name FROM issue_assignees
                       WHERE task_id = ? ORDER BY external_id""",
                    (task_id,),
                ).fetchall()
                assignees = tuple(
                    IssueAssignee(
                        external_id=item["external_id"],
                        login=item["login"],
                        display_name=item["display_name"],
                    )
                    for item in assignee_rows
                )
                issue = IssueProvenance(
                    provider=fact["provider"],
                    instance_id=task.source.instance_id,
                    instance_web_root=fact["web_root"],
                    repository_id=fact["repository_id"],
                    repository_external_id=fact["repository_external_id"],
                    repository_path=fact["repository_path"],
                    repository_web_path=fact["repository_web_path"],
                    issue_external_id=fact["external_issue_id"],
                    number=fact["number"],
                    source_state=fact["source_state"],
                    workflow_value=fact["workflow_value"],
                    assignees=assignees,
                    assignees_known=bool(fact["assignees_known"]),
                )
            body_row = connection.execute(
                "SELECT description FROM task_bodies WHERE task_id = ?", (task_id,)
            ).fetchone()
            project = None
            if task.project_id is not None:
                project_row = connection.execute(
                    "SELECT id, name, display_color FROM projects WHERE id = ?",
                    (task.project_id,),
                ).fetchone()
                if project_row is not None:
                    project = Project(**dict(project_row))
            reminders_list = None
            if task.source.namespace == "apple_reminders":
                reminders_list = connection.execute(
                    "SELECT name FROM reminders_lists WHERE list_id = ? AND selected = 1",
                    (task.source_collection_ref,),
                ).fetchone()
            connection.execute("COMMIT")
            return TaskDetailSnapshot(
                task=task,
                description=body_row["description"] if body_row is not None else None,
                project=project,
                source_states=tuple(source_states),
                stale=(
                    any(state.stale for state in source_states)
                    if issue is None
                    else all(state.stale for state in source_states)
                ),
                issue=issue,
                reminders_list_name=reminders_list["name"] if reminders_list else None,
            )
        except (ValidationError, ValueError, TypeError, KeyError):
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise sqlite3.DatabaseError("stored task data is invalid") from None
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
