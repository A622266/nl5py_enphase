# Copyright 2024 Enphase Energy, Inc.
#
#    Licensed under the Apache License, Version 2.0 (the "License");
#    you may not use this file except in compliance with the License.
#    You may obtain a copy of the License at
#
#        http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS,
#    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#    See the License for the specific language governing permissions and
#    limitations under the License.

import pandas as pd
import numpy as np
from .nl5_dll.commands import *
import ctypes as ct

# decorator which will check for NL5 errors
def check(func):
    def checked(*args, **kwargs):
        returned = func(*args, **kwargs)

        # check for any NL5 errors and throw exception if there is an error
        error = NL5_GetError()
        if error != b"OK":
            raise Exception(error.decode("utf-8"))

        return returned

    return checked


# component states accepted by Schematic.set_component_state
COMPONENT_STATES = {"normal": 0, "short": 1, "open": 2}


def _raise_on_failure(returned):
    """Raise the NL5 error message if a DLL call returned a negative code."""
    if returned < 0:
        raise Exception(NL5_GetError().decode("utf-8"))
    return returned


class Schematic:
    # set by convert_to_netlist to stop save() overwriting the original drawing
    _converted = False

    @check
    def __init__(self, filename):
        self.circuit = NL5_Open(filename.encode())

    @classmethod
    def new(cls):
        """
        Create an empty NL5 netlist. It has no file name, so use saveas() to
        write it to disk.
        """
        schematic = cls.__new__(cls)
        schematic.circuit = _raise_on_failure(NL5_NewNetlist())
        return schematic

    def convert_to_netlist(self):
        """
        Convert the loaded schematic to an NL5 netlist, which allows components
        to be added, deleted and reconnected. The netlist has no drawing (wires
        or component placement), so save() is disabled afterwards because it
        would overwrite the original file. Use saveas() with a new file name.
        """
        _raise_on_failure(NL5_ConvertToNetlist(self.circuit))
        self._converted = True

    @property
    def is_netlist(self):
        """True if the loaded schematic is an NL5 netlist."""
        # no component has an empty name, so this never deletes anything, and
        # the error says whether netlist editing is allowed at all
        NL5_DeleteCmp(self.circuit, b"")
        return b"only netlist is supported" not in NL5_GetError()

    def _require_trace_deletion_support(self):
        # with DLL 4.5 netlists, deleting traces either crashes Python with a
        # segmentation fault or reports success without deleting anything
        if self.is_netlist:
            raise Exception(
                "The NL5 DLL cannot delete traces from a netlist. Delete traces "
                "before calling convert_to_netlist(), or build a new netlist."
            )

    def add_component(self, component_type, name, nodes, model=None, **params):
        """
        Add a component to a netlist.

        component_type is the NL5 netlist type, such as "R_R" or "C_C". nodes
        is a sequence of node numbers, one for each pin, in pin order. model is
        the optional component model, such as "Step". Remaining keyword
        arguments set component parameters: numbers are set as values and
        strings as text (for formulas and list entries).

        If any step fails, the component is removed and the error is raised.
        """
        _raise_on_failure(
            NL5_AddCmp(self.circuit, component_type.encode(), name.encode())
        )

        try:
            self.set_nodes(name, nodes)

            # the model determines which parameters exist, so it is set first
            if model is not None:
                self.set_text(f"{name}.model", model)

            for param, value in params.items():
                setter = self.set_text if isinstance(value, str) else self.set_value
                setter(f"{name}.{param}", value)
        except Exception:
            NL5_DeleteCmp(self.circuit, name.encode())
            raise

    @check
    def delete_component(self, name):
        """
        Delete a netlist component. A component with a V, I or P trace cannot
        be deleted: simulating with such a trace left behind can crash Python,
        and netlist traces cannot be removed. Use set_component_state() or
        disable_component() instead.
        """
        traces = self.get_trace_names() + self.get_ac_trace_names()
        dangling = [t for t in (f"V({name})", f"I({name})", f"P({name})") if t in traces]
        if dangling and self.is_netlist:
            raise Exception(f"Cannot delete {name} while it has traces: {dangling}")

        NL5_DeleteCmp(self.circuit, name.encode())

    def get_nodes(self, name):
        """Return the node numbers of a netlist component, in pin order."""
        nodes = []
        value = ct.c_double()
        while (
            NL5_GetValue(self.circuit, f"{name}.node{len(nodes)}".encode(), value) == 0
        ):
            nodes.append(int(value.value))

        # every component has at least one pin, so no nodes means a real error
        if not nodes:
            raise Exception(NL5_GetError().decode("utf-8"))

        return tuple(nodes)

    def set_nodes(self, name, nodes):
        """
        Connect the pins of a netlist component. nodes is a sequence of
        non-negative node numbers, one for each pin, in pin order.
        """
        nodes = tuple(nodes)

        # the DLL silently changes negative and fractional node numbers
        if not all(isinstance(n, (int, np.integer)) and n >= 0 for n in nodes):
            raise ValueError(f"Node numbers must be non-negative integers: {nodes}")

        num_pins = len(self.get_nodes(name))
        if len(nodes) != num_pins:
            raise ValueError(f"{name} has {num_pins} pins, but got nodes {nodes}")

        for pin, node in enumerate(nodes):
            self.set_value(f"{name}.node{pin}", node)

    @check
    def disable_component(self, name):
        NL5_DisableCmp(self.circuit, name.encode())

    @check
    def enable_component(self, name):
        NL5_EnableCmp(self.circuit, name.encode())

    @check
    def set_component_state(self, name, state):
        """state is "normal", "short" or "open"."""
        NL5_SetCmpState(self.circuit, name.encode(), COMPONENT_STATES[state])

    def add_variable(self, name, value=None):
        """
        Add a schematic variable, optionally setting it to a number or to the
        text of a formula.
        """
        _raise_on_failure(NL5_AddVar(self.circuit, name.encode()))

        if value is None:
            return

        try:
            setter = self.set_text if isinstance(value, str) else self.set_value
            setter(name, value)
        except Exception:
            NL5_DeleteVar(self.circuit, name.encode())
            raise

    @check
    def delete_variable(self, name):
        NL5_DeleteVar(self.circuit, name.encode())

    @check
    def set_value(self, name, value):
        NL5_SetValue(self.circuit, name.encode(), value)

    @check
    def set_text(self, name, text):
        NL5_SetText(self.circuit, f"{name}".encode(), text.encode())

    @check
    def get_value(self, name):
        value = ct.c_double()
        NL5_GetValue(self.circuit, name.encode(), value)
        return value.value

    @check
    def get_text(self, name, length=100):
        text = ct.create_string_buffer(length)
        NL5_GetText(self.circuit, name.encode(), text, length)
        return text.value.decode("utf-8")

    @check
    def simulate_transient(self, screen, step):
        NL5_SetStep(self.circuit, step)
        NL5_Start(self.circuit)
        NL5_Simulate(self.circuit, screen)

    @check
    def simulate_interval(self, screen, step):
        NL5_SetStep(self.circuit, step)
        NL5_Start(self.circuit)
        NL5_SimulateInterval(self.circuit, screen)

    @check
    def continue_transient(self, screen, step):
        NL5_SetStep(self.circuit, step)
        NL5_Simulate(self.circuit, screen)

    @check
    def continue_interval(self, screen, step):
        NL5_SetStep(self.circuit, step)
        NL5_SimulateInterval(self.circuit, screen)
    

    def get_trace_names(self, length=100):
        num_traces = NL5_GetTracesSize(self.circuit)
        trace_names = num_traces * [""]
        for i in range(num_traces):
            trace_number = NL5_GetTraceAt(self.circuit, i)

            trace_name = ct.create_string_buffer(length)
            NL5_GetTraceName(self.circuit, trace_number, trace_name, length)
            trace_names[i] = trace_name.value.decode("utf-8")
        return trace_names

    @check
    def add_trace(self, name, trace_type="Func"):
        # map the correct trace adding function
        func = {
            "V": NL5_AddVTrace,
            "I": NL5_AddITrace,
            "P": NL5_AddPTrace,
            "Var": NL5_AddVarTrace,
            "Func": NL5_AddFuncTrace,
            "Data": NL5_AddDataTrace,
        }[trace_type]

        func(self.circuit, f"{name}".encode())

    @check
    def delete_trace(self, name):
        self._require_trace_deletion_support()
        trace_number = self.get_trace_number(name)
        NL5_DeleteTrace(self.circuit, trace_number)

    def clear_traces(self):
        self._require_trace_deletion_support()
        trace_number = NL5_GetTraceAt(self.circuit, 0)
        while trace_number >= 0:
            NL5_DeleteTrace(self.circuit, trace_number)
            trace_number = NL5_GetTraceAt(self.circuit, 0)

    @check
    def get_trace_number(self, trace):
        return NL5_GetTrace(self.circuit, trace.encode())

    @check
    def get_data_at(self, trace, n):
        trace_number = self.get_trace_number(trace)

        t = ct.c_double()
        data = ct.c_double()
        NL5_GetDataAt(self.circuit, trace_number, n, t, data)

        return t.value, data.value
    
    @check
    def get_last_data(self, trace):
        trace_number = self.get_trace_number(trace)

        t = ct.c_double()
        data = ct.c_double()
        NL5_GetLastData(self.circuit, trace_number, t, data)

        return t.value, data.value

    @check
    def get_trace_data(self, trace):
        trace_number = self.get_trace_number(trace)

        # get the data length
        n = NL5_GetDataSize(self.circuit, trace_number)

        # extract the data
        data = np.empty((2, n))
        for i in range(n):
            data[:, i] = self.get_data_at(trace, i)

        # convert to a pandas series
        return pd.Series(index=data[0, :], data=data[1, :], name=trace)

    def get_data(self, traces=None, fill=True):
        # if no traces are specified, assume user wants all traces
        if traces is None:
            traces = self.get_trace_names()

        # concatenate the data into a single DataFrame
        data = pd.concat(
            [self.get_trace_data(trace) for trace in traces], axis=1, sort=True
        )

        if fill:
            data.ffill(inplace=True)

        return data

    @check
    def set_ac_source(self, name):
        NL5_SetACSource(self.circuit, name.encode())

    @check
    def add_ac_trace(self, name, trace_type="Func"):
        # map the correct trace adding function
        func = {
            "V": NL5_AddVACTrace,
            "I": NL5_AddIACTrace,
            "Func": NL5_AddFuncACTrace,
        }[trace_type]

        func(self.circuit, f"{name}".encode())

    @check
    def add_z_trace(self, name=""):
        """Z trace for Z-meter component name, or for the AC source if empty."""
        NL5_AddZACTrace(self.circuit, name.encode())

    @check
    def add_y_trace(self, name=""):
        """Y trace for Z-meter component name, or for the AC source if empty."""
        NL5_AddYACTrace(self.circuit, name.encode())

    @check
    def add_gamma_trace(self):
        NL5_AddGammaACTrace(self.circuit)

    @check
    def add_vswr_trace(self):
        NL5_AddVSWRACTrace(self.circuit)

    @check
    def add_loop_trace(self):
        NL5_AddLoopACTrace(self.circuit)

    def get_ac_trace_names(self, length=100):
        num_traces = _raise_on_failure(NL5_GetACTracesSize(self.circuit))
        trace_names = num_traces * [""]
        for i in range(num_traces):
            trace_number = NL5_GetACTraceAt(self.circuit, i)

            trace_name = ct.create_string_buffer(length)
            NL5_GetACTraceName(self.circuit, trace_number, trace_name, length)
            trace_names[i] = trace_name.value.decode("utf-8")
        return trace_names

    @check
    def delete_ac_trace(self, name):
        self._require_trace_deletion_support()
        trace_number = self.get_ac_trace_number(name)
        NL5_DeleteACTrace(self.circuit, trace_number)

    @check
    def clear_ac_traces(self):
        self._require_trace_deletion_support()
        NL5_DeleteAllACTraces(self.circuit)

    @check
    def simulate_ac(self, start_frequency, stop_frequency, num_points, log_scale=True):
        NL5_SetAC(
            self.circuit, start_frequency, stop_frequency, num_points, int(log_scale)
        )
        NL5_CalcAC(self.circuit)

    @check
    def get_ac_trace_number(self, trace):
        return NL5_GetACTrace(self.circuit, trace.encode())

    @check
    def get_ac_data_at(self, trace, n):
        trace_number = self.get_ac_trace_number(trace)

        f = ct.c_double()
        mag = ct.c_double()
        phase = ct.c_double()
        NL5_GetACDataAt(self.circuit, trace_number, n, f, mag, phase)

        return f.value, mag.value, phase.value

    @check
    def get_ac_trace_data(self, trace):
        trace_number = self.get_ac_trace_number(trace)

        # get the data length
        n = NL5_GetACDataSize(self.circuit, trace_number)

        # extract the data
        data = np.empty((3, n))
        for i in range(n):
            data[:, i] = self.get_ac_data_at(trace, i)

        # convert to a dataframe with a hierarchical index
        df = pd.concat(
            {
                trace: pd.DataFrame(
                    index=data[0, :],
                    data={"magnitude": data[1, :], "phase": data[2, :]},
                )
            },
            axis=1,
        )

        return df

    @check
    def get_ac_data(self, traces):
        return pd.concat(
            [self.get_ac_trace_data(trace) for trace in traces], axis=1, sort=True
        ).ffill()

    @check
    def save(self):
        """
        Save to the file the schematic was opened from. This remains the target
        even after saveas().
        """
        if self._converted:
            raise Exception(
                "save() would overwrite the original schematic with a netlist. "
                "Use saveas() with a new file name."
            )
        NL5_Save(self.circuit)

    @check
    def saveas(self, filename):
        NL5_SaveAs(self.circuit, filename.encode())
    
    @check
    def load_filter_params(self, name, b, a, analog=True):
        """
        name is the name of the F(s) or F(z) block in the NL5 schematic.
        b is an array of the numerator values and a is an array of the demonitaor
        values. Normally these coefficients are calculated using functions from scipy.signal.
        This function transfers the caclculated coefficients to the NL5 schematic.
        """

        # Ensure 'analog' is a boolean and either True or False
        if not isinstance(analog, bool):
            raise TypeError("analog must be a boolean (True or False).")

        # Ensure 'a' and 'b' are list or numpy array
        if not isinstance(a, (list, np.ndarray)):
            raise TypeError("'a' must be a list or numpy array.")
        if not isinstance(b, (list, np.ndarray)):
            raise TypeError("'b' must be a list or numpy array.")

        # Ensure length is between 1 and 5
        if not (1 <= len(a) <= 6):
            raise ValueError("Length of 'a' and 'b' must be between 1 and 5.")

        # Determine the number of coefficients to set (max of a and b length)
        num_coeff = max(len(a), len(b))

        # Zero pad b and a to num_coeff
        if analog:
            b = [0.0] * (num_coeff - len(b)) + list(b)
        else:
            b = list(b) + [0.0] * (num_coeff - len(b))
            a = list(a) + [0.0] * (num_coeff - len(a))

            # Set the model type according to the length of a/b
            model = "Poly" + str(len(a) - 1)
            self.set_text(name + ".model", model)
            print(f'model set = {model}')
            print(f'model read = {self.get_text(name + ".model")}')

       # Set the filter parameters dynamically
        if analog:
            # Reverse order for analog
            for i in range(len(b)):
                val = b[len(b) - 1 - i]
                print(f"Setting {name}.b{i} = {val}")
                self.set_value(f"{name}.b{i}", val)
            for i in range(len(a)):
                val = a[len(a) - 1 - i]
                print(f"Setting {name}.a{i} = {val}")
                self.set_value(f"{name}.a{i}", val)
        else:
            # Normal order for digital
            for i in range(len(b)):
                val = b[i]
                print(f"Setting {name}.b{i} = {val}")
                self.set_value(f"{name}.b{i}", val)
            for i in range(len(a)):
                val = a[i]
                print(f"Setting {name}.a{i} = {val}")
                self.set_value(f"{name}.a{i}", val)

