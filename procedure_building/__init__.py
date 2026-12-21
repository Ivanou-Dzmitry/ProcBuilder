from . import properties
from . import library
from . import generator
from . import swap
from . import export
from . import presets
from . import authoring
from . import viewport
from . import ui

modules = (properties, library, generator, swap, export, presets, authoring, viewport, ui)


def register():
    for module in modules:
        module.register()


def unregister():
    for module in reversed(modules):
        module.unregister()
