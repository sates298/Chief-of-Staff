import Foundation
import EventKit
import Darwin

// This executable is packaged as a stable application bundle by cos-reminders-setup.
struct Selection: Decodable { let list_id: String; let generation: Int; let last_order: Int }
struct Selections: Decodable { let lists: [Selection] }
final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

enum Failure: Error { case invalid, network, denied, timeout }
let directory = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/ChiefOfStaffReminders", isDirectory: true)
let tokenURL = directory.appendingPathComponent("token")
let originURL = directory.appendingPathComponent("origin")
let arguments = CommandLine.arguments
let store = EKEventStore()

func requestAccess() throws {
    guard #available(macOS 14.0, *) else { throw Failure.denied }
    let semaphore = DispatchSemaphore(value: 0)
    var granted = false
    store.requestFullAccessToReminders { value, _ in granted = value; semaphore.signal() }
    guard semaphore.wait(timeout: .now() + 120) == .success, granted else { throw Failure.denied }
}

func readPrivate(_ url: URL) throws -> String {
    let attrs = try FileManager.default.attributesOfItem(atPath: url.path)
    guard let type = attrs[.type] as? FileAttributeType, type == .typeRegular,
          let mode = attrs[.posixPermissions] as? NSNumber, mode.intValue & 0o077 == 0,
          let owner = attrs[.ownerAccountID] as? NSNumber, owner.uint32Value == getuid() else { throw Failure.invalid }
    return try String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
}

func send(_ path: String, token: String, origin: String, body: Any? = nil) throws -> Data {
    guard let components = URLComponents(string: origin), components.scheme == "http", components.host == "127.0.0.1", components.user == nil, components.password == nil, components.path.isEmpty, components.query == nil, components.fragment == nil,
          let url = URL(string: origin + "/api/integrations/reminders/machine/" + path) else { throw Failure.invalid }
    let configuration = URLSessionConfiguration.ephemeral
    configuration.httpShouldSetCookies = false
    configuration.urlCache = nil
    configuration.connectionProxyDictionary = [:]
    configuration.timeoutIntervalForRequest = 20
    let delegate = NoRedirect()
    let session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
    defer { session.invalidateAndCancel() }
    var request = URLRequest(url: url)
    request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
    if let body = body {
        let data = try JSONSerialization.data(withJSONObject: body)
        guard data.count <= 4 * 1024 * 1024 else { throw Failure.invalid }
        request.httpMethod = "POST"
        request.httpBody = data
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    }
    let semaphore = DispatchSemaphore(value: 0)
    var result: Data?
    let task = session.dataTask(with: request) { data, response, error in
        if error == nil, let response = response as? HTTPURLResponse, response.statusCode == 200, let data = data, data.count < 2 * 1024 * 1024 { result = data }
        semaphore.signal()
    }
    task.resume()
    guard semaphore.wait(timeout: .now() + 25) == .success else { task.cancel(); throw Failure.timeout }
    guard let result = result else { throw Failure.network }
    return result
}

func deadline(_ components: DateComponents?) throws -> [String: Any]? {
    guard var value = components else { return nil }
    guard let year = value.year, let month = value.month, let day = value.day else { throw Failure.invalid }
    var validation = Calendar(identifier: .gregorian)
    validation.timeZone = TimeZone(secondsFromGMT: 0)!
    guard let dateOnly = validation.date(from: DateComponents(year: year, month: month, day: day)) else { throw Failure.invalid }
    let checked = validation.dateComponents([.year, .month, .day], from: dateOnly)
    guard checked.year == year, checked.month == month, checked.day == day else { throw Failure.invalid }
    if value.hour == nil && value.minute == nil && value.second == nil {
        return ["kind": "date", "value": String(format: "%04d-%02d-%02d", year, month, day)]
    }
    guard let hour = value.hour, let minute = value.minute, (0...23).contains(hour), (0...59).contains(minute), (0...59).contains(value.second ?? 0) else { throw Failure.invalid }
    guard let zone = value.timeZone else {
        return ["kind": "floating", "value": String(format: "%04d-%02d-%02dT%02d:%02d:%02d", year, month, day, hour, minute, value.second ?? 0)]
    }
    var calendar = value.calendar ?? Calendar(identifier: .gregorian)
    calendar.timeZone = zone
    value.calendar = calendar
    guard let date = calendar.date(from: value) else { throw Failure.invalid }
    let actual = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: date)
    guard actual.year == year, actual.month == month, actual.day == day, actual.hour == hour, actual.minute == minute else { throw Failure.invalid }
    return ["kind": "instant", "value": ISO8601DateFormatter().string(from: date)]
}

func fetch(_ list: EKCalendar) throws -> [EKReminder] {
    let semaphore = DispatchSemaphore(value: 0)
    var result: [EKReminder]?
    let predicate = store.predicateForIncompleteReminders(withDueDateStarting: nil, ending: nil, calendars: [list])
    let request = store.fetchReminders(matching: predicate) { value in result = value; semaphore.signal() }
    guard semaphore.wait(timeout: .now() + 30) == .success else { store.cancelFetchRequest(request); throw Failure.timeout }
    guard let result = result, result.count <= 10000 else { throw Failure.invalid }
    return result
}

func run() throws {
    guard #available(macOS 14.0, *), EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else { throw Failure.denied }
    alarm(240)
    defer { alarm(0) }
    let token = try readPrivate(tokenURL)
    let origin = try readPrivate(originURL)
    let lockPath = directory.appendingPathComponent("scan.lock").path
    let fd = open(lockPath, O_CREAT | O_RDWR | O_NOFOLLOW, 0o600)
    guard fd >= 0 else { throw Failure.invalid }
    defer { flock(fd, LOCK_UN); close(fd) }
    guard flock(fd, LOCK_EX | LOCK_NB) == 0 else { return }
    let selections = try JSONDecoder().decode(Selections.self, from: send("selection", token: token, origin: origin))
    let lists = store.calendars(for: .reminder)
    let catalog: [[String: String]] = lists.map { ["id": $0.calendarIdentifier, "name": $0.title] }
    _ = try send("catalog", token: token, origin: origin, body: ["lists": catalog])
    for selected in selections.lists {
        var snapshot: [String: Any] = ["list_id": selected.list_id, "generation": selected.generation, "order": selected.last_order + 1, "complete": false, "items": []]
        do {
            guard let list = lists.first(where: { $0.calendarIdentifier == selected.list_id }) else { throw Failure.invalid }
            let reminders = try fetch(list)
            var items: [[String: Any]] = []
            var identifiers = Set<String>()
            for reminder in reminders {
                guard !reminder.isCompleted, !reminder.calendarItemIdentifier.isEmpty, reminder.calendarItemIdentifier.unicodeScalars.count <= 1024, identifiers.insert(reminder.calendarItemIdentifier).inserted, let title = reminder.title, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, title.unicodeScalars.count <= 4096, (0...9).contains(reminder.priority), (reminder.notes?.unicodeScalars.count ?? 0) <= 262144 else { throw Failure.invalid }
                var item: [String: Any] = ["id": reminder.calendarItemIdentifier, "title": title, "priority": reminder.priority]
                if let due = reminder.dueDateComponents, let zone = due.timeZone { item["deadline_source_timezone"] = zone.identifier }
                if let notes = reminder.notes { item["notes"] = notes }
                if let due = try deadline(reminder.dueDateComponents) { item["deadline"] = due }
                items.append(item)
            }
            snapshot["items"] = items
            snapshot["complete"] = true
            // Validate the entire snapshot before sending; failures retain the old checkpoint.
            let data = try JSONSerialization.data(withJSONObject: snapshot)
            guard data.count <= 4 * 1024 * 1024 else { throw Failure.invalid }
        } catch {
            snapshot["items"] = []
            snapshot["complete"] = false
        }
        _ = try? send("snapshot", token: token, origin: origin, body: snapshot)
    }
}

DispatchQueue.global().async {
    do {
        if arguments.count == 2 && arguments[1] == "--consent" { try requestAccess() }
        else if arguments.count == 1 { try run() }
        else { throw Failure.invalid }
        exit(0)
    } catch {
        // Never log source identifiers or content.
        fputs("Reminders helper unavailable\n", stderr)
        exit(1)
    }
}
dispatchMain()
