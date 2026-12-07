#!/bin/sh
############################################################
# Description: Script that executes a Python script with proper
# settings in this build.
#
# Author(s):   Anders Henja
#
# Copyright:   Swedish Meteorological and Hydrological Institute, 2011
#
# History:  2011-08-30 Created by Anders Henja
############################################################
# SPDX-License-Identifier: LGPL-3.0-or-later
SCRIPTPATH="$( cd -- "$(dirname "$0")" >/dev/null 2>&1 ; pwd -P )"  || exit 255

DEF_MK_FILE="${SCRIPTPATH}/../def.mk"

if [ ! -f "${DEF_MK_FILE}" ]; then
    echo "configure has not been run"
    exit 255
fi

RESULT=0

# RAVES MKF FILE
RAVE_ROOT_DIR=$(grep -F RAVE_ROOT_DIR "${DEF_MK_FILE}" | sed -e"s/\(RAVE_ROOT_DIR=[ \t]*\)//")
RAVE_ROOT_MKFILE="$RAVE_ROOT_DIR/mkf/def.mk"

# Identify python version
PYTHON_BIN=$(grep -F PYTHON_BIN "${RAVE_ROOT_MKFILE}" | sed -e "s/\(PYTHON_BIN=[ \t]*\)//")
if [ "$PYTHON_BIN" = "" ]; then
    PYTHON_BIN=python
fi

# HLHDFS MKF FILE
HLHDF_MKFFILE=$(grep -F HLHDF_HLDEF_MK_FILE "${RAVE_ROOT_MKFILE}" | sed -e"s/\(HLHDF_HLDEF_MK_FILE=[ \t]*\)//")

# Get HDF5s ld path from hlhdfs mkf file
HDF5_LDPATH=$(grep -F HDF5_LIBDIR "${HLHDF_MKFFILE}" | sed -e"s/\(HDF5_LIBDIR=[ \t]*-L\)//")

# Get HLHDFs libpath from raves mkf file
HLHDF_LDPATH=$(grep -F HLHDF_LIB_DIR "${RAVE_ROOT_MKFILE}" | sed -e"s/\(HLHDF_LIB_DIR=[ \t]*\)//")

RBPATH="${SCRIPTPATH}/../pyropo"
RAVE_LDPATH="${RAVE_ROOT_DIR}/lib"
for flag in $(sed -n 's/^[A-Z_]*_LIB_DIR[[:blank:]]*=[[:blank:]]*//p' "$RAVE_ROOT_MKFILE" "$DEF_MK_FILE"); do
    case "$flag" in -L*) RAVE_LDPATH="${RAVE_LDPATH}:${flag#-L}" ;; esac
done
RACK_LDPATH="${SCRIPTPATH}/../ropo"
XRUNNERPATH="${SCRIPTPATH}/../test/lib"

# Special hack for mac osx.
ISMACOS=no
case $(uname -s) in
    Darwin*)
        ISMACOS=yes
        ;;
    darwin*)
        ISMACOS=yes
        ;;
esac

if [ "x$ISMACOS" = "xyes" ]; then
    if [ "$DYLD_LIBRARY_PATH" != "" ]; then
        export DYLD_LIBRARY_PATH="${RACK_LDPATH}:${RAVE_LDPATH}:${HLHDF_LDPATH}:${HDF5_LDPATH}:${DYLD_LIBRARY_PATH}"
    else
        export DYLD_LIBRARY_PATH="${RACK_LDPATH}:${RAVE_LDPATH}:${HLHDF_LDPATH}:${HDF5_LDPATH}"
    fi
else
    if [ "$LD_LIBRARY_PATH" != "" ]; then
        export LD_LIBRARY_PATH="${RACK_LDPATH}:${RAVE_LDPATH}:${HLHDF_LDPATH}:${HDF5_LDPATH}:${LD_LIBRARY_PATH}"
    else
        export LD_LIBRARY_PATH="${RACK_LDPATH}:${RAVE_LDPATH}:${HLHDF_LDPATH}:${HDF5_LDPATH}"
    fi
fi

export RACKPATH="${RAVE_ROOT_DIR}/Lib:${HLHDF_LDPATH}:${RBPATH}:${XRUNNERPATH}:${SCRIPTPATH}"

if test "${PYTHONPATH}" != ""; then
    export PYTHONPATH="${RACKPATH}:${PYTHONPATH}"
else
    export PYTHONPATH="${RACKPATH}"
fi

# Syntax: run_python_script <pyscript> [<dir> - if script should be executed in a particular directory]
# Syntax: run_python_script <pyscript> -- [script arguments]
if [ "$#" -ge 2 ] && [ "$2" = "--" ]; then
    PYSCRIPT="$1"
    shift 2
    exec "$PYTHON_BIN" -u "$PYSCRIPT" "$@"
fi

NARGS=$#
PYSCRIPT=
DIRNAME=
if [ $NARGS -eq 1 ]; then
    PYSCRIPT=$($PYTHON_BIN -c "import os;print(os.path.abspath(\"$1\"))")
elif [ $NARGS -eq 2 ]; then
    PYSCRIPT=$($PYTHON_BIN -c "import os;print(os.path.abspath(\"$1\"))")
    DIRNAME="$2"
elif [ $NARGS -eq 0 ]; then
    # Do nothing
    PYSCRIPT=
    DIRNAME=
else
    echo "Unknown command"
    exit 255
fi

if [ "$DIRNAME" != "" ]; then
    cd "$DIRNAME" || exit 255
fi

if [ "$PYSCRIPT" != "" ]; then
    #valgrind --leak-check=full --show-reachable=yes
    $PYTHON_BIN "$PYSCRIPT"
else
    $PYTHON_BIN
fi

VAL=$?
if [ $VAL != 0 ]; then
    RESULT=$VAL
fi

# EXIT WITH A STATUS CODE, 0 == OK, ANY OTHER VALUE = FAIL
exit $RESULT
