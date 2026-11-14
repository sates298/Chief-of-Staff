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

func deliver(_ key: inout Data, composeContextArguments: [String]) throws {
    let process = Process()
    process.currentDirectoryURL = repoRoot
    process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    process.arguments = (
        ["docker", "compose"]
            + composeContextArguments
            + ["exec", "-T", "backend", "python", "-m", "app.security.key_handoff"]
    )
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

func composeContextArguments(_ arguments: [String]) throws -> [String] {
    var projectName: String?
    var projectDirectory: String?
    var composeFiles: [String] = []
    var envFiles: [String] = []
    var suppliedContext = false
    var index = 0
    while index < arguments.count {
        guard index + 1 < arguments.count else {
            throw NSError(domain: "CoSSecurityArguments", code: 2)
        }
        let option = arguments[index]
        let value = arguments[index + 1]
        guard !value.isEmpty else {
            throw NSError(domain: "CoSSecurityArguments", code: 2)
        }
        switch option {
        case "--project-name":
            guard projectName == nil else {
                throw NSError(domain: "CoSSecurityArguments", code: 2)
            }
            projectName = value
            suppliedContext = true
        case "--project-directory":
            guard projectDirectory == nil else {
                throw NSError(domain: "CoSSecurityArguments", code: 2)
            }
            projectDirectory = value
            suppliedContext = true
        case "--compose-file":
            composeFiles.append(value)
            suppliedContext = true
        case "--env-file":
            envFiles.append(value)
            suppliedContext = true
        default:
            throw NSError(domain: "CoSSecurityArguments", code: 2)
        }
        index += 2
    }
    guard suppliedContext else { return [] }
    guard
        let projectName,
        let projectDirectory,
        !composeFiles.isEmpty
    else {
        throw NSError(domain: "CoSSecurityArguments", code: 2)
    }
    var result = ["--project-name", projectName, "--project-directory", projectDirectory]
    for envFile in envFiles {
        result += ["--env-file", envFile]
    }
    for composeFile in composeFiles {
        result += ["--file", composeFile]
    }
    return result
}

func runCompose(_ arguments: [String], context: [String]) -> Bool {
    let process = Process()
    process.currentDirectoryURL = repoRoot
    process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    process.arguments = ["docker", "compose"] + context + arguments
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

func credentialVaultIsEmpty(context: [String]) -> Bool {
    runCompose(
        [
            "exec", "-T", "backend", "python", "-m",
            "app.security.key_handoff", "assert-empty-vault",
        ],
        context: context
    )
}

func stopBackend(context: [String]) -> Bool {
    runCompose(["stop", "backend"], context: context)
}

func startBackend(context: [String]) -> Bool {
    runCompose(["start", "backend"], context: context)
}

func printUsage() {
    fputs(
        "Usage: swift scripts/cos-security.swift <init-key|unlock|reset-key|validate-compose-context> [--project-name NAME --project-directory DIR --compose-file FILE ...] [--env-file FILE ...]\n",
        stderr
    )
}

let commandLineArguments = Array(CommandLine.arguments.dropFirst())
let command = commandLineArguments.first ?? ""
if command == "--help" || command == "help" {
    printUsage()
    exit(0)
}
let composeContext: [String]
do {
    composeContext = try composeContextArguments(
        Array(commandLineArguments.dropFirst())
    )
} catch {
    printUsage()
    fputs("Compose context options are incomplete or invalid.\n", stderr)
    exit(2)
}
do {
    switch command {
    case "validate-compose-context":
        guard !composeContext.isEmpty else {
            printUsage()
            exit(2)
        }
        guard runCompose(["config", "-q"], context: composeContext) else {
            fputs("The selected Compose context failed configuration validation.\n", stderr)
            exit(1)
        }
        print("The selected Compose context is valid; no service was started or changed.")
    case "init-key":
        do {
            var existing = try loadKey()
            existing.resetBytes(in: 0..<existing.count)
            fputs("A credential key already exists; no key was changed.\n", stderr)
            exit(1)
        } catch let error as NSError
            where error.domain == "CoSSecurity" && error.code == Int(errSecItemNotFound) {
            guard credentialVaultIsEmpty(context: composeContext) else {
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
        try deliver(&key, composeContextArguments: composeContext)
        print("Key delivered through stdin; reload Integracje to unlock credentials.")
    case "reset-key":
        fputs("This makes existing encrypted credentials unusable. Reconnect every account and manually revoke old Google grants at https://myaccount.google.com/permissions.\nType \(confirmation) to continue: ", stderr)
        guard readLine() == confirmation else {
            fputs("Reset cancelled; the Keychain item was not changed.\n", stderr)
            exit(1)
        }
        guard stopBackend(context: composeContext) else {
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
        guard startBackend(context: composeContext) else {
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
