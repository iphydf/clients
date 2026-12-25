import UIKit
import XCTest

/// Touches the screen of the simulator for `./test`, because simctl can't. The
/// script writes each command to a numbered file in `FOLDER`, and we write the
/// answer next to it.
final class Driver: XCTestCase {
    struct Command: Decodable {
        let action: String
        /// Whether this is for a question of the system, which isn't part of the app.
        var system: Bool?
        /// Another app to read, if it's running.
        var bundle: String?
        /// Points on the screen.
        var at: [CGFloat]?
        var to: [CGFloat]?
        var seconds: TimeInterval?
        var text: String?
    }

    struct Answer: Encodable {
        var nodes: [Node]?
        var size: [CGFloat]?
        var shown: Bool?
        /// Whether the field with the cursor has several lines.
        var lines: Bool?
        var problem: String?
    }

    struct Node: Encodable {
        let text: String
        /// Switches have 0 or 1.
        let value: String
        let at: [CGFloat]
        let size: [CGFloat]
        let field: Bool
    }

    private var problem: String?

    /// The script decides what's an error.
    override func record(_ issue: XCTIssue) {
        problem = issue.compactDescription
    }

    func testCommands() throws {
        let environment = ProcessInfo.processInfo.environment
        let folder = URL(fileURLWithPath: try XCTUnwrap(environment["FOLDER"]))
        let app = XCUIApplication(bundleIdentifier: try XCTUnwrap(environment["APP"]))
        for number in 1... {
            let file = folder.appendingPathComponent("\(number)")
            while !FileManager.default.fileExists(atPath: file.path) {
                RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
            }
            let command = try JSONDecoder().decode(Command.self, from: Data(contentsOf: file))
            problem = nil
            var answer = Answer()
            if command.action != "quit" {
                carryOut(command, app, &answer)
            }
            answer.problem = problem
            try JSONEncoder().encode(answer).write(to: folder.appendingPathComponent("\(number).answer"), options: .atomic)
            if command.action == "quit" {
                return
            }
        }
    }

    private func carryOut(_ command: Command, _ app: XCUIApplication, _ answer: inout Answer) {
        let screen = command.system == true ? XCUIApplication(bundleIdentifier: "com.apple.springboard") : app
        func point(_ place: [CGFloat]?) -> XCUICoordinate {
            let place = place ?? [0, 0]
            return screen.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: place[0], dy: place[1]))
        }
        switch command.action {
        case "read":
            if let bundle = command.bundle {
                let other = XCUIApplication(bundleIdentifier: bundle)
                answer.nodes = [.runningForeground, .runningBackground].contains(other.state) ? nodes(other) : []
            } else {
                answer.nodes = nodes(screen)
            }
        case "size": answer.size = [screen.frame.width, screen.frame.height]
        case "tap": point(command.at).tap()
        case "hold": point(command.at).press(forDuration: command.seconds ?? 1)
        case "drag":
            let start = command.at ?? [0, 0], end = command.to ?? [0, 0], seconds = command.seconds ?? 0.5
            let speed = hypot(end[0] - start[0], end[1] - start[1]) / CGFloat(seconds)
            // Slow drags hold at the end so that the page doesn't keep scrolling.
            point(start).press(forDuration: 0.05, thenDragTo: point(end), withVelocity: XCUIGestureVelocity(speed),
                               thenHoldForDuration: seconds < 0.2 ? 0 : 0.3)
        case "type": app.typeText(command.text ?? "")
        case "press":
            // The keyboard only corrects what comes from its own keys.
            for letter in command.text ?? "" {
                let names = letter == " " ? ["space"] : [String(letter), letter.uppercased(), letter.lowercased()]
                let keys = names.map { app.keyboards.keys[$0] }
                (keys.first { $0.exists } ?? keys[0]).tap()
            }
        case "keyboard":
            let keyboard = app.keyboards.firstMatch
            answer.shown = keyboard.exists
            answer.size = keyboard.exists ? [keyboard.frame.minX, keyboard.frame.minY] : nil
            answer.lines = app.textViews.matching(NSPredicate(format: "hasKeyboardFocus == true")).firstMatch.exists
        case "home": XCUIDevice.shared.press(.home)
        case "turn": XCUIDevice.shared.orientation = command.text == "wide" ? .landscapeLeft : .portrait
        case "open": app.activate()
        default: problem = "unknown command: \(command.action)"
        }
    }

    private func nodes(_ app: XCUIApplication) -> [Node] {
        var found: [Node] = []
        do {
            let page = try app.snapshot()
            read(page, in: page.frame, &found)
        } catch {
            problem = "\(error)"
        }
        return found
    }

    /// Collect everything with a text that isn't scrolled away. What's on top comes
    /// last. Returns whether there is a text, also if it's scrolled away.
    @discardableResult
    private func read(_ view: XCUIElementSnapshot, in visible: CGRect, _ found: inout [Node]) -> Bool {
        let value = view.value as? String ?? ""
        let field = [.textField, .secureTextField, .textView, .searchField].contains(view.elementType)
        let text = [field ? value : view.label, view.label, value, view.placeholderValue ?? ""].first { !$0.isEmpty }
        let part = view.frame.intersection(visible)
        let clips = [.window, .scrollView, .table, .collectionView].contains(view.elementType)
        var inside: [Node] = []
        var container = false
        for child in view.children where read(child, in: clips ? part : visible, &inside) {
            container = true
        }
        // The text of a container is the text of everything inside of it. We leave out
        // what only peeks out, because the script couldn't tap it.
        let enough = min(8, view.frame.height / 2)
        if let text, part.width >= 1, part.height >= max(1, enough), !container || view.elementType != .other {
            found.append(Node(text: text, value: value, at: [part.midX, part.midY], size: [part.width, part.height],
                              field: field))
        }
        found += inside
        return container || text != nil
    }
}
