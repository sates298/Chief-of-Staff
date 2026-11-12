import type { Availability, Badge, BriefPresentation, DisplayTask, Project } from "./brief";

const ready: Availability = "ready";
const projects: Project[] = [
  { id: "project-atlas", name: "Atlas", display_color: "#345cc1" },
  { id: "project-boreal", name: "Boreal", display_color: "#8750a9" },
  { id: "project-personal", name: "Osobiste", display_color: "#28775c" },
];
const badge = (kind: Badge["kind"], label: string): Badge => ({ kind, label });
const task = (
  id: string,
  title: string,
  status: string,
  projectId: string | null,
  badges: Badge[],
  blocked = false,
  priority: "low" | "normal" | "high" | null = null,
): DisplayTask => ({
  id,
  title,
  status,
  projectId,
  sourceLabel: "Lista przykładowa",
  blocked,
  priority,
  badges,
});
const sampleEvent = (id: string, title: string, time: string, calendarName: string) => ({
  id,
  title,
  time,
  timeStatus: "upcoming" as const,
  calendarNames: [calendarName],
  category: "commitment" as const,
  participation: "accepted" as const,
  availability: true,
  linkedBlocks: [],
  warnings: [],
  relationshipReview: false,
});
export const sample: BriefPresentation = {
  date: "2026-11-07",
  timezone: "Europe/Warsaw",
  activeTaskProjectIds: ["project-atlas", "project-boreal", "project-personal"],
  projects,
  summary: {
    data: {
      narrative:
        "Masz dziś trzy spotkania. Propozycja dla Atlas ma termin o 16:00. Przed jutrzejszym demo Boreal warto sprawdzić scenariusze.",
    },
    availability: ready,
    stale: false,
    reasonCode: null,
  },
  metrics: [
    { id: "events", value: 3, availability: ready, stale: false },
    { id: "context_events", value: 0, availability: ready, stale: false },
    { id: "optional_events", value: 0, availability: ready, stale: false },
    { id: "tasks", value: 3, availability: ready, stale: false },
    { id: "important_messages", value: 2, availability: ready, stale: false },
    { id: "alerts", value: 1, availability: ready, stale: false },
  ],
  timeline: {
    data: {
      main: [
        sampleEvent("sample-event-01", "Planowanie tygodnia", "09:00–09:30", "Kalendarz przykładowy"),
        sampleEvent("sample-event-02", "Przegląd rozwiązania", "11:00–12:00", "Kalendarz przykładowy"),
        sampleEvent("sample-event-03", "Rozmowa z klientem", "15:00–15:30", "Kalendarz przykładowy"),
      ],
      context: [],
      optional: [],
      excluded: [],
      conflicts: [],
      eventCount: 3,
      contextualCount: 0,
      optionalCount: 0,
      excludedCount: 0,
      countUncertain: false,
      countExplanation: null,
    },
    availability: ready,
    stale: false,
    reasonCode: null,
  },
  tasks: {
    data: {
      today: [
        task("sample-task-01", "Wysłać propozycję do klienta", "W toku", "project-atlas", [
          badge("deadline", "Termin dziś · 16:00"),
          badge("planned", "Zaplanowane na dziś"),
        ]),
        task("sample-task-02", "Sprawdzić scenariusze przed demo", "Do zrobienia", "project-boreal", [
          badge("suggestion", "Sugestia CoS"),
        ]),
        task("sample-task-03", "Dokończyć opis rozwiązania", "W toku", "project-atlas", [
          badge("planned", "Zaplanowane na dziś"),
        ]),
        task("sample-task-04", "Umówić przegląd samochodu", "Otwarte", "project-personal", [
          badge("planned", "Zaplanowane na dziś"),
        ]),
      ],
      optional: [
        task("sample-task-05", "Kupić baterie do czujnika", "Otwarte", "project-personal", [
          badge("opportunity", "Przy zakupach"),
        ]),
        task("sample-task-06", "Przejrzeć bibliotekę do eksportu", "Backlog", "project-atlas", [
          badge("opportunity", "Wolne 20–30 min"),
        ]),
        task("sample-task-07", "Uporządkować zdjęcia", "Otwarte", "project-personal", [
          badge("opportunity", "W domu · bez terminu"),
        ]),
        task(
          "sample-task-10",
          "Uzgodnić dostępność środowiska",
          "Backlog",
          null,
          [badge("blocked", "Zablokowane")],
          true,
          "high",
        ),
      ],
      future: [
        task("sample-task-08", "Demo Boreal", "Do zrobienia", "project-boreal", [
          badge("planned", "Jutro · 10:00"),
        ]),
        task("sample-task-09", "Opłacić ubezpieczenie", "Otwarte", "project-personal", [
          badge("deadline", "Piątek · termin"),
        ]),
      ],
      pendingRules: [],
    },
    availability: ready,
    stale: false,
    reasonCode: null,
  },
  attention: {
    data: [
      {
        id: "sample-attention-01",
        title: "Propozycja dla klienta nadal w toku",
        detail: "Przed wysłaniem potrzebna jest końcowa weryfikacja.",
        projectId: "project-atlas",
        label: "Termin dziś · 16:00",
        badges: [badge("deadline", "Termin dziś · 16:00")],
      },
    ],
    availability: ready,
    stale: false,
    reasonCode: null,
  },
  messages: {
    data: [
      {
        id: "sample-message-01",
        title: "Potwierdzenie zakresu propozycji",
        detail: "Klient prosi o potwierdzenie przed wysłaniem dokumentu.",
        sourceLabel: "Skrzynka przykładowa",
        projectId: "project-atlas",
        badges: [badge("action_required", "Wymaga odpowiedzi")],
      },
      {
        id: "sample-message-02",
        title: "Agenda jutrzejszego demo",
        detail: "Zespół przesłał scenariusze i kolejność prezentacji.",
        sourceLabel: "Skrzynka przykładowa",
        projectId: "project-boreal",
        badges: [badge("worth_reading", "Warto przeczytać")],
      },
    ],
    availability: ready,
    stale: false,
    reasonCode: null,
  },
  changes: {
    data: [
      { id: "sample-change-01", time: "09:40", title: "Rozmowa z klientem przesunięta na 15:00", detail: "Wcześniej 14:30 · kalendarz służbowy", projectId: "project-boreal", badges: [] },
      { id: "sample-change-02", time: "09:25", title: "Nowa wiadomość dotycząca zakresu propozycji", detail: "Uwzględniona w ważnych wiadomościach", projectId: "project-atlas", badges: [] },
      { id: "sample-change-03", time: "08:50", title: "„Odebrać przesyłkę” oznaczone jako ukończone", detail: "Zmiana w Przypomnieniach", projectId: "project-personal", badges: [] },
    ],
    availability: ready,
    stale: false,
    reasonCode: null,
  },
};
