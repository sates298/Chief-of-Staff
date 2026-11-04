import type { Brief } from "./brief";

// Illustrative data only; it is never presented as connected source data.
export const sample: Brief = {
  summary: "Masz dziś trzy spotkania. Propozycja dla Atlas ma termin o 16:00. Przed jutrzejszym demo Boreal warto sprawdzić scenariusze. Dwie wiadomości wymagają przejrzenia. Opcjonalne sprawy możesz zostawić na wolną chwilę.",
  metrics: ["3", "3", "2", "1"],
  tasks: [
    {
      title: "Wysłać propozycję do klienta",
      project: "Atlas",
      status: "W toku",
      source: "TaskNotes",
      kind: "deadline",
      timing: "Termin dziś · 16:00",
      reason: "Ustalony termin",
      group: "today"
    },
    {
      title: "Sprawdzić scenariusze przed demo",
      project: "Boreal",
      status: "Do zrobienia",
      source: "TaskNotes",
      kind: "suggestion",
      timing: "Sugestia CoS",
      reason: "Demo jutro o 10:00",
      group: "today"
    },
    {
      title: "Dokończyć opis rozwiązania",
      project: "Atlas",
      status: "W toku",
      source: "TaskNotes",
      kind: "planned",
      timing: "Zaplanowane na dziś",
      reason: "Twój plan",
      group: "today"
    },
    {
      title: "Umówić przegląd samochodu",
      project: "Osobiste",
      status: "Otwarte",
      source: "Przypomnienia",
      kind: "planned",
      timing: "Zaplanowane na dziś",
      reason: "Twój plan",
      group: "today"
    },
    {
      title: "Kupić baterie do czujnika",
      project: "Osobiste",
      status: "Otwarte",
      source: "Przypomnienia",
      kind: "optional",
      timing: "Przy zakupach",
      group: "optional"
    },
    {
      title: "Przejrzeć bibliotekę do eksportu",
      project: "Atlas",
      status: "Backlog",
      source: "TaskNotes",
      kind: "optional",
      timing: "Wolne 20–30 min",
      group: "optional"
    },
    {
      title: "Uporządkować zdjęcia",
      project: "Osobiste",
      status: "Otwarte",
      source: "Przypomnienia",
      kind: "optional",
      timing: "W domu · bez terminu",
      group: "optional"
    },
    {
      title: "Demo Boreal",
      project: "Boreal",
      status: "Do zrobienia",
      source: "TaskNotes",
      kind: "planned",
      timing: "Jutro · 10:00",
      group: "future"
    },
    {
      title: "Opłacić ubezpieczenie",
      project: "Osobiste",
      status: "Otwarte",
      source: "Przypomnienia",
      kind: "deadline",
      timing: "Piątek · termin",
      group: "future"
    },
  ],
  timeline: [
    {
      time: "09:00–09:30",
      title: "Planowanie tygodnia",
      detail: "Kalendarz służbowy"
    },
    {
      time: "11:00–12:00",
      title: "Przegląd rozwiązania",
      project: "Atlas",
      detail: "Kalendarz służbowy"
    },
    {
      time: "15:00–15:30",
      title: "Rozmowa z klientem",
      project: "Boreal",
      detail: "Kalendarz służbowy"
    },
  ],
  attention: [{ label: "Termin dziś · 16:00", kind: "deadline", title: "Propozycja dla klienta nadal w toku", project: "Atlas", detail: "Przed wysłaniem potrzebna jest końcowa weryfikacja." }],
  messages: [
    {
      label: "Wymaga odpowiedzi",
      kind: "deadline",
      title: "Potwierdzenie zakresu propozycji",
      project: "Atlas",
      detail: "Klient prosi o potwierdzenie przed wysłaniem dokumentu."
    },
    {
      label: "Warto przeczytać",
      title: "Agenda jutrzejszego demo",
      project: "Boreal",
      detail: "Zespół przesłał scenariusze i kolejność prezentacji."
    },
  ],
  changes: [
    {
      time: "09:40",
      title: "Rozmowa z klientem przesunięta na 15:00",
      project: "Boreal",
      detail: "Wcześniej 14:30 · kalendarz służbowy"
    },
    {
      time: "09:25",
      title: "Nowa wiadomość dotycząca zakresu propozycji",
      project: "Atlas",
      detail: "Uwzględniona w ważnych wiadomościach"
    },
    {
      time: "08:50",
      title: "„Odebrać przesyłkę” oznaczone jako ukończone",
      project: "Osobiste",
      detail: "Zmiana w Przypomnieniach"
    },
  ],
};
