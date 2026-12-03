from .math_tools import add
from .weather import get
from .time_tools import get_current_time
from .files import list_files, search_in_files, read_file, edit_file, write_file, delete_file, rename_file
from .web import search_web, fetch_url
from .sandbox import run_python, install_package, run_command
ALL_TOOLS = [add, get, get_current_time, list_files, search_in_files, read_file, edit_file, write_file, delete_file, rename_file, search_web, fetch_url, run_python, install_package, run_command]
TOOL_MAP = {t.__name__: t for t in ALL_TOOLS}
MUTATING_TOOLS = {
    "write_file",
    "edit_file",
    "delete_file",
    "rename_file",
    "run_python",
    "install_package",
    "run_command",
}