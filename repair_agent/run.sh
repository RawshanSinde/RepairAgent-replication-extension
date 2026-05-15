#!/usr/bin/env bash

function find_python_command() {
    for candidate in python3.10 python3.11 python3.12 python3.13 python3 python; do
        if command -v "$candidate" &> /dev/null
        then
            echo "$candidate"
            return 0
        fi
    done

    echo "Python not found. Please install Python."
    exit 1
}

function ensure_virtualenv() {
    local base_python="$1"
    local py_version
    py_version=$("$base_python" -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")

    VENV_DIR=".venv-py${py_version/./}"
    VENV_PYTHON="$VENV_DIR/bin/python"

    if [ ! -x "$VENV_PYTHON" ]
    then
        echo "Creating project virtualenv in $VENV_DIR..."
        "$base_python" -m venv "$VENV_DIR" || exit 1
    fi

    if ! "$VENV_PYTHON" -c "import pkg_resources" &> /dev/null
    then
        echo "Bootstrapping packaging tools in $VENV_DIR..."
        "$VENV_PYTHON" -m pip install --upgrade pip setuptools wheel || exit 1
    fi
}

PYTHON_CMD=$(find_python_command)
if $PYTHON_CMD -c "import sys; sys.exit(sys.version_info < (3, 10))"; then
    ensure_virtualenv "$PYTHON_CMD"

    "$VENV_PYTHON" scripts/check_requirements.py requirements.txt
    if [ $? -eq 1 ]
    then
        echo Installing missing packages...
        "$VENV_PYTHON" -m pip install -r requirements.txt || exit 1
    fi
    "$VENV_PYTHON" -m autogpt "$@"
    if [[ -t 0 && -t 1 ]]; then
        read -r -p "Press any key to continue..."
    fi
else
    echo "Python 3.10 or higher is required to run Auto GPT."
fi
