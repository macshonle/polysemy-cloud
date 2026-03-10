"""Tests for Java and Kotlin export extraction."""

from pathlib import Path

from depnav.analyzer_java import extract_java_exports


def _write(base: Path, rel: str, content: str) -> None:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def test_java_public_class_and_interface(tmp_path):
    _write(tmp_path, "src/com/myapp/Client.java", """
package com.myapp;

public class HttpClient {
    public void fetch() {}
}

public interface Repository {
    void save(Object entity);
}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "HttpClient" in names
    assert "Repository" in names

    kinds = {e.name: e.kind for e in exports}
    assert kinds["HttpClient"] == "class"
    assert kinds["Repository"] == "interface"


def test_java_enum_and_annotation(tmp_path):
    _write(tmp_path, "src/com/myapp/Types.java", """
package com.example;

public enum Status {
    ACTIVE, INACTIVE
}

public @interface Inject {}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "Status" in names
    assert "Inject" in names

    kinds = {e.name: e.kind for e in exports}
    assert kinds["Status"] == "enum"
    assert kinds["Inject"] == "type"


def test_java_public_constants(tmp_path):
    _write(tmp_path, "src/com/myapp/Constants.java", """
package com.example;

public class Constants {
    public static final int MAX_RETRIES = 3;
    public static final String DEFAULT_URL = "http://example.com";
}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "Constants" in names
    assert "MAX_RETRIES" in names
    assert "DEFAULT_URL" in names


def test_java_abstract_and_final_class(tmp_path):
    _write(tmp_path, "src/com/myapp/Base.java", """
public abstract class AbstractHandler {}
public final class ImmutableConfig {}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "AbstractHandler" in names
    assert "ImmutableConfig" in names


def test_java_record(tmp_path):
    _write(tmp_path, "src/com/myapp/Record.java", """
public record Point(int x, int y) {}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "Point" in names


def test_java_skips_test_dirs(tmp_path):
    _write(tmp_path, "src/main/Real.java", "public class RealClass {}")
    _write(tmp_path, "src/test/FakeTest.java", "public class FakeTestClass {}")
    _write(tmp_path, "build/generated/Gen.java", "public class GenClass {}")

    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "RealClass" in names
    assert "FakeTestClass" not in names
    assert "GenClass" not in names


def test_kotlin_public_by_default(tmp_path):
    _write(tmp_path, "src/main/kotlin/Lib.kt", """
class DataModel(val id: Int)

object Registry {
    fun lookup(key: String): Any? = null
}

interface Converter<T> {
    fun convert(input: T): String
}

fun processData(items: List<String>): Int = items.size

val VERSION = "1.0"

typealias Callback = (String) -> Unit

enum class Color { RED, GREEN, BLUE }

annotation class Experimental
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "DataModel" in names
    assert "Registry" in names
    assert "Converter" in names
    assert "processData" in names
    assert "VERSION" in names
    assert "Callback" in names
    assert "Color" in names
    assert "Experimental" in names


def test_kotlin_private_excluded(tmp_path):
    _write(tmp_path, "src/main/kotlin/Internal.kt", """
private class Secret {}
internal class InternalHelper {}
class PublicVisible {}
private fun hiddenFn() {}
internal val internalVal = 42
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "PublicVisible" in names
    assert "Secret" not in names
    assert "InternalHelper" not in names
    assert "hiddenFn" not in names
    assert "internalVal" not in names


def test_java_filters_trivial(tmp_path):
    _write(tmp_path, "src/Trivial.java", """
public class Object {}
public class X {}
""")
    exports = extract_java_exports(tmp_path, "example")
    names = {e.name for e in exports}
    assert "Object" not in names  # trivial
    assert "X" not in names  # len <= 1
