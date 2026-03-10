"""Tests for Swift/Objective-C export extraction."""

from pathlib import Path

from depnav.analyzer_swift import extract_swift_exports


def _write(base: Path, rel: str, content: str) -> None:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def test_swift_public_class_and_struct(tmp_path):
    _write(tmp_path, "Sources/Lib.swift", """
public class NetworkClient {
    public func fetch() {}
}

public struct Config {
    public var timeout: Int
}

open class BaseHandler {}
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "NetworkClient" in names
    assert "Config" in names
    assert "BaseHandler" in names


def test_swift_protocol_and_enum(tmp_path):
    _write(tmp_path, "Sources/Proto.swift", """
public protocol Delegate {
    func didFinish()
}

public enum Status {
    case active
    case inactive
}
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "Delegate" in names
    assert "Status" in names

    kinds = {e.name: e.kind for e in exports}
    assert kinds["Delegate"] == "protocol"
    assert kinds["Status"] == "enum"


def test_swift_func_and_typealias(tmp_path):
    _write(tmp_path, "Sources/Utils.swift", """
public func createSession() -> Session {}
public typealias Handler = (Result) -> Void
public static func shared() -> Self {}
public let defaultTimeout = 30
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "createSession" in names
    assert "Handler" in names
    assert "defaultTimeout" in names


def test_swift_skips_test_dirs(tmp_path):
    _write(tmp_path, "Sources/Real.swift", "public class RealClass {}")
    _write(tmp_path, "Tests/Fake.swift", "public class TestClass {}")
    _write(tmp_path, "Example/Demo.swift", "public class DemoClass {}")

    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "RealClass" in names
    assert "TestClass" not in names
    assert "DemoClass" not in names


def test_swift_filters_trivial_names(tmp_path):
    _write(tmp_path, "Sources/Trivial.swift", """
public class A {}
public func init() {}
public protocol Protocol {}
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    # Single-char names and trivial names should be filtered
    assert "A" not in names  # len <= 1
    assert "Protocol" not in names  # trivial


def test_objc_interface_and_protocol(tmp_path):
    _write(tmp_path, "Sources/MyLib.h", """
@interface AFNetworkManager : NSObject
- (void)fetch;
@end

@protocol AFDelegate <NSObject>
- (void)didFinish;
@end

typedef NS_ENUM(NSInteger, AFStatus) {
    AFStatusActive,
    AFStatusInactive,
};
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "AFNetworkManager" in names
    assert "AFDelegate" in names
    assert "AFStatus" in names

    kinds = {e.name: e.kind for e in exports}
    assert kinds["AFNetworkManager"] == "class"
    assert kinds["AFDelegate"] == "protocol"
    assert kinds["AFStatus"] == "enum"


def test_swift_actor(tmp_path):
    _write(tmp_path, "Sources/Actor.swift", """
public actor DataStore {
    var items: [String] = []
}
""")
    exports = extract_swift_exports(tmp_path, "mylib")
    names = {e.name for e in exports}
    assert "DataStore" in names
