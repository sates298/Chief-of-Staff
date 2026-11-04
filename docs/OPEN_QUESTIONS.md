# Open questions

- How should Google and iCloud calendars, Apple Reminders, Obsidian TaskNotes, and email be accessed and authorized?
- What normalized data contracts, synchronization schedules, failure handling, and freshness indicators are needed?
- What persistence, secrets management, and retention are appropriate for personal data?
- Which AI model and orchestration approach should produce briefings, and under what refresh policy?
- What are the deployment, authentication, PWA, and mobile requirements?
- Is a UI component library useful once interactions extend beyond the current shell?
- How do source dates, lists, tags, project identifiers, and explicit user intent distinguish daily plans, true deadlines, optional opportunities, and future tasks? Workflow status alone is insufficient; a reminder date must not silently become a hard deadline.
- How should projects be matched across providers and how should their color assignments be stored once real data is connected? The current presentation uses stable identities within the supplied data.
