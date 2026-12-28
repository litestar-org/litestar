from typing import TYPE_CHECKING, Any

from sphinx.ext.autodoc import ClassDocumenter

if TYPE_CHECKING:
    from sphinx.application import Sphinx


def setup(app: "Sphinx") -> dict[str, bool]:
    # drop together with 'autodoc_use_legacy_class_based': https://github.com/sphinx-doc/sphinx/issues/14089
    original = getattr(ClassDocumenter, "_generate", None)
    if original is None:
        return {"parallel_read_safe": True, "parallel_write_safe": True}

    def _generate(
        self: Any,
        more_content: Any = None,
        real_modname: str | None = None,
        check_module: bool = False,
        all_members: bool = False,
    ) -> None:
        original(self, more_content=more_content, check_module=check_module, all_members=all_members)

    ClassDocumenter._generate = _generate  # type: ignore[method-assign]

    return {"parallel_read_safe": True, "parallel_write_safe": True}
