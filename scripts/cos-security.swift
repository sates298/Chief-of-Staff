import Foundation
import Security

let service = "ChiefOfStaff.CredentialEncryption.v1"
let account = "credential-encryption-key"
let keyLength = 32
let confirmation = "RESET COS CREDENTIAL VAULT AND RECONNECT"
let repoRoot = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent()
    .deletingLastPathComponent()

func query() -> [String: Any] {
    [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: service,
        kSecAttrAccount as String: account,
        kSecAttrSynchronizable as String: false,
    ]
}

func loadKey() throws -> Data {
    var attributes = query()
    attributes[kSecReturnData as String] = true
    attributes[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(attributes as CFDictionary, &result)
    guard status == errSecSuccess, let key = result as? Data, key.count == keyLength else {
        throw NSError(domain: "CoSSecurity", code: Int(status))
    }
    return key
}

func createKey() throws -> Data {
    var key = Data(count: keyLength)
    let randomStatus = key.withUnsafeMutableBytes { buffer in
        SecRandomCopyBytes(kSecRandomDefault, buffer.count, buffer.baseAddress!)
    }
    guard randomStatus == errSecSuccess else {
        key.resetBytes(in: 0..<key.count)
        throw NSError(domain: "CoSSecurity", code: Int(randomStatus))
    }
    var attributes = query()
    attributes[kSecValueData as String] = key
    attributes[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
    let status = SecItemAdd(attributes as CFDictionary, nil)
    guard status == errSecSuccess else {
        key.resetBytes(in: 0..<key.count)
        throw NSError(domain: "CoSSecurity", code: Int(status))
    }
    return key
}

func removeKey() throws {
    let status = SecItemDelete(query() as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else {
        throw NSError(domain: "CoSSecurity", code: Int(status))
    }
}

func deliver(_ key: inout Data) throws {
    let process = Process()
    process.currentDirectoryURL = repoRoot
    process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    process.arguments = [
        "docker", "compose", "exec", "-T", "backend",
        "python", "-m", "app.security.key_handoff",
    ]
    let input = Pipe()
    process.standardInput = input
    process.standardOutput = FileHandle.nullDevice
    process.standardError = FileHandle.nullDevice
    try process.run()
    do {
        try input.fileHandleForWriting.write(contentsOf: key)
        try input.fileHandleForWriting.close()
    } catch {
        process.terminate()
        key.resetBytes(in: 0..<key.count)
        throw error
    }
    process.waitUntilExit()
    key.resetBytes(in: 0..<key.count)
    guard process.terminationStatus == 0 else {
        throw NSError(domain: "CoSSecurity", code: Int(process.terminationStatus))
    }
}

func runCompose(_ arguments: [String]) -> Bool {
    let process = Process()
    process.currentDirectoryURL = repoRoot
    process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    process.arguments = ["docker", "compose"] + arguments
    process.standardInput = FileHandle.nullDevice
    process.standardOutput = FileHandle.nullDevice
    process.standardError = FileHandle.nullDevice
    do {
        try process.run()
        process.waitUntilExit()
        return process.terminationStatus == 0
    } catch {
        return false
    }
}

func credentialVaultIsEmpty() -> Bool {
    runCompose([
        "exec", "-T", "backend", "python", "-m",
        "app.security.key_handoff", "assert-empty-vault",
    ])
}

func stopBackend() -> Bool {
    runCompose(["stop", "backend"])
}

func startBackend() -> Bool {
    runCompose(["start", "backend"])
}

func printUsage() {
    fputs("Usage: swift scripts/cos-security.swift init-key|unlock|reset-key\n", stderr)
}

let command = CommandLine.arguments.dropFirst().first ?? ""
do {
    switch command {
    case "init-key":
        do {
            var existing = try loadKey()
            existing.resetBytes(in: 0..<existing.count)
            fputs("A credential key already exists; no key was changed.\n", stderr)
            exit(1)
        } catch let error as NSError
            where error.domain == "CoSSecurity" && error.code == Int(errSecItemNotFound) {
            guard credentialVaultIsEmpty() else {
                fputs(
                    "The credential vault is non-empty or could not be inspected; init-key refused. Use confirmed reset-key and manually revoke old Google grants at https://myaccount.google.com/permissions.\n",
                    stderr
                )
                exit(1)
            }
            var key = try createKey()
            key.resetBytes(in: 0..<key.count)
            print("Created the CoS credential key in macOS Keychain.")
        }
    case "unlock":
        var key = try loadKey()
        try deliver(&key)
        print("Key delivered through stdin; reload Integracje to unlock credentials.")
    case "reset-key":
        fputs("This makes existing encrypted credentials unusable. Reconnect every account and manually revoke old Google grants at https://myaccount.google.com/permissions.\nType \(confirmation) to continue: ", stderr)
        guard readLine() == confirmation else {
            fputs("Reset cancelled; the Keychain item was not changed.\n", stderr)
            exit(1)
        }
        guard stopBackend() else {
            fputs("The backend could not be stopped; the Keychain key was not changed.\n", stderr)
            exit(1)
        }
        do {
            try removeKey()
            var key = try createKey()
            key.resetBytes(in: 0..<key.count)
        } catch {
            fputs("Keychain replacement failed; the backend remains stopped and no secret material was printed.\n", stderr)
            exit(1)
        }
        guard startBackend() else {
            fputs("The key changed but the backend did not start; leave it stopped and inspect Compose before use.\n", stderr)
            exit(1)
        }
        print("Replaced the Keychain key after stopping the backend; it started locked and affected accounts require reconnection.")
    default:
        printUsage()
        exit(2)
    }
} catch {
    fputs("Credential key operation failed; no secret material was printed. Check Keychain access, Compose state, and the backend logs.\n", stderr)
    exit(1)
}
