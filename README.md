# `nl5py`

Python library for interfacing to the [NL5](https://sidelinesoft.com/nl5/) DLL based circuit simulator

`nl5py` is a Python interface for modifying, simulating, and extracting data from NL5 schematics using the [NL5](https://sidelinesoft.com/nl5/) DLL circuit simulator.  There are plans in the future to also support the HTTP API for interfacing to open schmatics in the regular [NL5](https://sidelinesoft.com/nl5/) program.

## Loading NL5 License
NL5 DLL can be used without a license, but will be limited to 20 components for tansient simulations.  If your schematic has more than 20 components and no license is detected, the following exception will be raised when you attempt to run a transient simulation.

```
Exception: NL5_Simulate: Too many components for Demo version
```

There are a few ways to include a license file. Either simply place an nl5.nll file in the same directory as the schematic file you are loading/simulating, or use the `load_license()` function.

```python
from nl5py import load_license
license_info = load_license("nl5.nll")
```

If you keep a single shared license file rather than copying it into every
project, set the `NL5_LICENSE_PATH` environment variable to its path and call
`load_license()` with no argument — it falls back to that variable.

```python
from nl5py import load_license
license_info = load_license()  # uses NL5_LICENSE_PATH
```

## Loading a Schematic
The `Schematic` class is the primary interface class.  You initialize the class with a path to an existing NL5 schematic file, which will load this into the NL5 DLL.

```python
from nl5py import Schematic
schematic = Schematic("analog.nl5")
```

## Modifying Circuit Parameters
You can modify the properties of circuit elements using the `set_value` method.

```python
schematic.set_value("C1", 2.1)  # change C1 to 2.1 Farads
schematic.set_value("C1.IC", 5.2) # Set the initial voltage of C1 to 5.2V
```

The library will verify that commands are recieved by the NL5 DLL without errors.  If an error is detected, it gets converted into an `Exception` and raised.

```python
schematic.set_value("C100", 2.1)  # C100 does not exist
```

Since `C100` does not exist in the schematic, it will throw the following exception:

```
Exception: NL5_SetValue: parameter C100 not found
```
### Modifying Subcircuits

If you want to modify elements in a subcircuit, you must do so using the `set_text` method and send all of the value changes as a string of comma deliminted commands.

```python
# Change C1 and C2 in the subcircuit inside X1
commands = ["C1 = 1", "C2 = 2"]
schematic.set_text("X1.Cmd", ",".join(commands))
```

If you want to set a value that needs to be comma deliminited, such as a PWL value, the PWL section should be in quotes.

```python
# C1 is a PWL capacitor
commands = ['C1.PWL = "1, 1, 2"', "C2 = 2"]
schematic.set_text("X1.Cmd", ",".join(commands))
```

## Netlists
A drawn schematic only allows parameter changes. An NL5 netlist also lets you add, delete and reconnect components, so you can build a circuit entirely from Python.

```python
from nl5py import Schematic

schematic = Schematic.new()
schematic.add_component("V_V", "V1", nodes=(1, 0), V=1)
schematic.add_component("R_R", "R1", nodes=(1, 2), R=1e3)
schematic.add_component("C_C", "C1", nodes=(2, 0), C=1e-6, IC=0)

schematic.add_trace("V(C1)")
schematic.simulate_transient(screen=5e-3, step=1e-6)
data = schematic.get_data()

schematic.saveas("rc_net.nl5")
```

`add_component` takes the netlist type, a name, one node number for each pin, an optional `model` (such as `"Step"`) and any component parameters. Numbers are set as values, and strings are set as text (for formulas and list entries). If any step fails, the component is not added.

If `IC` is left blank, as it is by default, a capacitor does not necessarily start at 0 V. Set `IC=0` if it should.

### Component Types and Pin Order
To find a component type name, view a schematic that uses it as an NL5 netlist, in the NL5 program or by calling `convert_to_netlist()` and `saveas()` and opening the file in a text editor.

| Type    | Component      | Pin order                                |
| ------- | -------------- | ---------------------------------------- |
| "R_R"   | Resistor       | two pins                                 |
| "C_C"   | Capacitor      | two pins                                 |
| "L_L"   | Inductor       | two pins                                 |
| "V_V"   | Voltage source | positive, negative                       |
| "I_I"   | Current source | current is driven out of the first pin   |
| "D_D"   | Diode          | anode, cathode                           |
| "label" | Label          | one pin                                  |

For other components, check the pin order against a converted schematic.

### Editing a Netlist

```python
schematic.get_nodes("R1")                    # (1, 2)
schematic.set_nodes("R1", (1, 3))
schematic.delete_component("R1")

schematic.add_variable("k", 2000)            # a number, or the text of a formula
schematic.delete_variable("k")
```

Component states also work on drawn schematics.

```python
schematic.set_component_state("R1", "short")  # "normal", "short" or "open"
schematic.disable_component("R1")
schematic.enable_component("R1")
```

### Converting a Drawn Schematic

```python
schematic = Schematic("analog.nl5")
schematic.convert_to_netlist()
schematic.saveas("analog_netlist.nl5")
```

A netlist has no wires or component placement. The DLL's save function always writes to the file that was originally opened, even after `saveas`, so `save()` is disabled after a conversion to protect your drawing. Use `saveas()` instead.

### Netlist Limitations
These apply to the bundled NL5 DLL (4.5 builds) and were found by testing the Linux libraries.

* **Traces cannot be deleted.** Deleting a single trace either crashes Python with a segmentation fault or reports success without deleting it, and deleting all traces reports success without deleting them. `delete_trace`, `clear_traces`, `delete_ac_trace` and `clear_ac_traces` raise an exception on netlists. Delete traces before converting, or build a new netlist.
* **A component with a V, I or P trace cannot be deleted**, because simulating with the leftover trace can crash Python. `delete_component` raises an exception instead.
* The low-level `NL5_Delete...` functions have none of these protections.
* The NL5 DLL manual states that netlists cannot be saved with simulation data.

## Transient Simulations

Before a transient simulation is run, the user must ensure that the circuit includes all the traces (voltages, currents, powers, etc) that they want to observe.  Traces can be added programmatically using the `add_trace` method.

```python
schematic.add_trace(name="C1", trace_type="V")  # add the voltage on C1
schematic.add_trace(name="C1", trace_type="I")  # add the current on C1
```

All of the NL5 trace types are supported via the following "trace_type" strings:

| trace_type | Description |
| ---------- | ----------- |
| "V"        | Voltage     |
| "I"        | Current     |
| "P"        | Power       |
| "Var"      | Variable    |
| "Func"     | Function    |
| "Data"     | Data        |

If no trace type is specified, it defaults to "Function".

```python
schematic.add_trace(name="V(C2)")  		 # add the voltage on C1 via a function trace
schematic.add_trace(name="V(C1)+V(C2)")  # add the sum of voltages on C1 and C2 via a function trace
```

You can get a current list of traces using the "get_trace_names" method.

```python
traces = schematic.get_trace_names()
print(traces)
```

You can clear all existing traces using the "clear_traces" method.

```python
schematic.clear_traces()
print(traces)
```

Running a transient simulation is done using the `simulate_transient` method.

```python
schematic.simulate_transient(screen=20, step=1e-3)
```

After a simulation has completed, data can be extracted using get_data.

```python
data = schematic.get_data(traces=["V(1)", "V(2)", "V(3)", "V(4)", "V(5)"])
```

If you simply want the data from all traces, you can run "get_data" with no arguments and traces will default to all traces currently added.

```python
data = schematic.get_data()
```

The data is returned in the form of a [pandas](https://pandas.pydata.org/) [dataframe](https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.html).

```python
print(data.head())
```
```
              V(1)      V(2)      V(3)      V(4)      V(5)
0.000000  0.000000  0.000000  0.000000  0.000000  0.000000
0.000250  0.015708  0.005236  0.005236  0.005236  0.005236
0.000500  0.031416  0.010472  0.010472  0.010472  0.010472
0.000667  0.041888  0.013963  0.013963  0.013963  0.013963
0.000833  0.052360  0.017453  0.017453  0.017453  0.017453
```

## AC Simulations

The `Schematic` class also supports AC simulations, which work in much the same way as the transient simulations.

```python
# set the AC source
schematic.set_ac_source("I1")

# add AC traces
# TODO: Does not yet appear to be supported by DLL API

# run simulation
schematic.simulate_ac(start_frequency=1e3, stop_frequency=1e6, num_points=5000)

# extract data
data = schematic.get_ac_data(traces=["V(1)", "V(2)"])
```

The data returned from `get_ac_data` is a hierarchical index'd data frame with magnitude and phase info for each signal.

```python
print(data.head())
```

```
            V(1)                       V(2)                               
            magnitude       phase      magnitude       phase
1000.000000  0.009758  179.121846       0.009758  179.121846
1199.839968  0.014131  178.946299       0.014131  178.946299
1399.679936  0.019365  178.770721       0.019365  178.770721
1599.519904  0.025496  178.595105       0.025496  178.595105
1799.359872  0.032566  178.419447       0.032566  178.419447
```

You can list AC traces with `get_ac_trace_names`, and on drawn schematics remove them with `delete_ac_trace` or `clear_ac_traces`.

`add_z_trace(name)` and `add_y_trace(name)` add impedance and admittance traces for the Z-meter component `name`. If no name is given, the trace is for the AC source, and the DLL leaves it unnamed, so its data cannot currently be read by name.

## Working with Filters
The [scipy.signal](https://scipy.org/) library has many powerful filtering functions.  These produce the transfer function coefficients that can be used with the F(s) and F(z) function components in NL5.  The method 'load_filter_params' is used to assign the numerators coefficients (the b's) and the denominator coefficients (the a's) to the NL5 component F(s) or F(z).  At present, only the 'ba' output format is supported.  'zpk' and 'sos' output formats are not directly supported.

### Method Prototype:  
load_filter_params(self, name, b, a, analog=True)

'name' is the name of the NL5 component F(s) or F(z), such as 'F1'

'b' are the numerator coefficients of the filter

'a' are the denominator coefficients of the filter

'analog' determines whether the coefficients a and b are for an analog or digital filter

### Notes

The user must take care not to assign coefficients from analog filter to the F(z) component nor coefficients from a digital filter to the F(s) component.

In the case of a digital filter, the user is reminded to set the z paramter in the advanced settings in NL5.

The maximum order of a filter is 5.  This is a limitation of the NL5 components F(s) and F(z)

### Analog Filter Example 
```python
lowcut = 100e3
highcut = 200e3
Wn = [2*np.pi*lowcut, 2*np.pi*highcut]

b, a = sl.butter(2, Wn=Wn, btype='bandpass', analog=True)
schematic.load_filter_params(name='F1', b=b, a=a, analog=True)
schematic.save()
```

### Digital Filter Example 
```python
fs = 1e6
cutoff = 100e3
Wn = cutoff / (fs / 2)  # Normalize cutoff to Nyquist

b, a = sl.butter(2, Wn=Wn, btype='lp', output='ba', analog=False)
schematic.load_filter_params(name='F2', b=b, a=a, analog=True)
schematic.save()
```