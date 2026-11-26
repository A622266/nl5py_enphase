import ctypes as ct
import os
import shutil

import numpy as np
import pytest

from nl5py import Schematic
from nl5py.nl5_dll.commands import (
    NL5_DeleteAllTraces,
    NL5_GetACDataAt,
    NL5_GetACTraceAt,
)

rc_file = os.path.join(os.path.dirname(__file__), "rc.nl5")


def make_rc():
    schematic = Schematic.new()
    schematic.add_component("V_V", "V1", nodes=(1, 0), V=1)
    schematic.add_component("R_R", "R1", nodes=(1, 2), R=1e3)
    schematic.add_component("C_C", "C1", nodes=(2, 0), C=1e-6, IC=0)
    return schematic


def final_value(schematic, trace, screen=1e-3, step=1e-6):
    schematic.add_trace(trace)
    schematic.simulate_interval(screen=screen, step=step)
    return schematic.get_last_data(trace)[1]


def first_magnitude(schematic, handle):
    f, mag, phase = ct.c_double(), ct.c_double(), ct.c_double()
    assert NL5_GetACDataAt(schematic.circuit, handle, 0, f, mag, phase) == 0
    return mag.value


def test_build_and_simulate_rc():
    assert final_value(make_rc(), "V(C1)") == pytest.approx(1 - np.exp(-1), rel=1e-3)


def test_save_and_reopen(tmp_path):
    path = str(tmp_path / "rc_net.nl5")
    make_rc().saveas(path)

    schematic = Schematic(path)
    assert schematic.get_nodes("R1") == (1, 2)
    assert final_value(schematic, "V(C1)") == pytest.approx(1 - np.exp(-1), rel=1e-3)


def test_new_netlist_has_no_file_to_save_to():
    with pytest.raises(Exception, match="no file name"):
        make_rc().save()


def test_model_is_set_before_parameters():
    schematic = Schematic.new()
    # V0 and V1 only exist once the model is Step
    schematic.add_component("V_V", "V1", nodes=(1, 0), model="Step", V1=5, V0=2)
    assert schematic.get_text("V1.model") == "Step"
    assert schematic.get_value("V1.V1") == 5
    assert schematic.get_value("V1.V0") == 2


@pytest.mark.parametrize(
    "kwargs, error",
    [
        (dict(nodes=(1,)), ValueError),
        (dict(nodes=(1, 2, 3)), ValueError),
        (dict(nodes=(1, -1)), ValueError),
        (dict(nodes=(1, 1.5)), ValueError),
        (dict(nodes=(1, 2), model="bogus"), Exception),
        (dict(nodes=(1, 2), bogus=1), Exception),
    ],
)
def test_failed_add_leaves_no_component(kwargs, error):
    schematic = Schematic.new()
    with pytest.raises(error):
        schematic.add_component("R_R", "R1", **kwargs)

    with pytest.raises(Exception):
        schematic.get_nodes("R1")


def test_duplicate_name_keeps_original_component():
    schematic = make_rc()
    with pytest.raises(Exception, match="already exists"):
        schematic.add_component("R_R", "R1", nodes=(3, 4))
    assert schematic.get_nodes("R1") == (1, 2)


def test_bad_component_type():
    with pytest.raises(Exception, match="wrong component type"):
        Schematic.new().add_component("bogus", "X1", nodes=(1, 0))


def test_set_nodes_and_delete_component():
    schematic = make_rc()
    schematic.set_nodes("R1", (3, 4))
    assert schematic.get_nodes("R1") == (3, 4)

    schematic.delete_component("R1")
    with pytest.raises(Exception, match="not found"):
        schematic.delete_component("R1")


def test_component_state():
    schematic = make_rc()
    schematic.set_component_state("R1", "short")
    assert final_value(schematic, "V(C1)") == pytest.approx(1)

    schematic.set_component_state("R1", "normal")
    with pytest.raises(KeyError):
        schematic.set_component_state("R1", "bogus")


def test_disable_enable_component():
    schematic = make_rc()
    schematic.disable_component("R1")
    assert final_value(schematic, "V(C1)") == pytest.approx(0)

    schematic.enable_component("R1")
    schematic.simulate_interval(screen=1e-3, step=1e-6)
    assert schematic.get_last_data("V(C1)")[1] == pytest.approx(
        1 - np.exp(-1), rel=1e-3
    )


def test_variables():
    schematic = make_rc()
    schematic.add_variable("k", 2000)
    schematic.set_text("R1.R", "=k")
    assert final_value(schematic, "V(C1)") == pytest.approx(1 - np.exp(-0.5), rel=1e-3)

    schematic.add_variable("m")
    schematic.delete_variable("m")
    with pytest.raises(Exception, match="not found"):
        schematic.delete_variable("m")


def test_convert_protects_original(tmp_path):
    original = tmp_path / "drawn.nl5"
    shutil.copy(rc_file, original)
    contents = original.read_bytes()

    schematic = Schematic(str(original))
    with pytest.raises(Exception, match="only netlist"):
        schematic.add_component("R_R", "R9", nodes=(1, 0))

    schematic.convert_to_netlist()
    schematic.add_component("R_R", "R9", nodes=(1, 0))
    with pytest.raises(Exception, match="overwrite"):
        schematic.save()

    # the DLL keeps the original as the save() target even after saveas()
    schematic.saveas(str(tmp_path / "netlist.nl5"))
    with pytest.raises(Exception, match="overwrite"):
        schematic.save()

    assert original.read_bytes() == contents
    assert Schematic(str(tmp_path / "netlist.nl5")).get_nodes("R9") == (1, 0)


def test_ac_traces_on_netlist():
    schematic = make_rc()
    schematic.set_ac_source("V1")
    schematic.add_ac_trace("C1", "V")
    schematic.add_z_trace()
    schematic.add_y_trace()
    schematic.add_gamma_trace()

    names = schematic.get_ac_trace_names()
    assert len(names) == 4
    assert "V(C1)" in names

    schematic.simulate_ac(start_frequency=10, stop_frequency=1e3, num_points=10)
    # the DLL leaves Z and Y traces for the AC source unnamed, so read by handle
    z, y = [
        first_magnitude(schematic, NL5_GetACTraceAt(schematic.circuit, i))
        for i in (1, 2)
    ]
    expected = abs(1e3 + 1 / (2j * np.pi * 10 * 1e-6))
    assert z == pytest.approx(expected, rel=1e-3)
    assert y == pytest.approx(1 / expected, rel=1e-3)


def test_delete_ac_traces_on_drawn_schematic():
    schematic = Schematic(rc_file)
    schematic.clear_ac_traces()
    schematic.add_ac_trace("C1", "V")
    schematic.add_ac_trace("R1", "V")

    schematic.delete_ac_trace("V(C1)")
    assert schematic.get_ac_trace_names() == ["V(R1)"]

    schematic.clear_ac_traces()
    assert schematic.get_ac_trace_names() == []


def make_netlist(kind, tmp_path):
    if kind == "new":
        return make_rc()
    if kind == "converted":
        schematic = Schematic(rc_file)
        schematic.convert_to_netlist()
        return schematic
    path = str(tmp_path / "reopened.nl5")
    make_rc().saveas(path)
    return Schematic(path)


@pytest.mark.parametrize("kind", ["new", "converted", "reopened"])
def test_netlist_refuses_trace_deletion(kind, tmp_path):
    schematic = make_netlist(kind, tmp_path)
    assert schematic.is_netlist
    schematic.add_trace("C1", "V")
    schematic.add_ac_trace("C1", "V")

    for delete in (
        lambda: schematic.delete_trace("V(C1)"),
        schematic.clear_traces,
        lambda: schematic.delete_ac_trace("V(C1)"),
        schematic.clear_ac_traces,
    ):
        with pytest.raises(Exception, match="cannot delete traces"):
            delete()


def test_drawn_schematic_is_not_netlist():
    assert not Schematic(rc_file).is_netlist


@pytest.mark.parametrize("add", ["add_trace", "add_ac_trace"])
def test_traced_component_cannot_be_deleted(add):
    schematic = make_rc()
    getattr(schematic, add)("C1", "V")
    with pytest.raises(Exception, match="while it has traces"):
        schematic.delete_component("C1")
    assert schematic.get_nodes("C1") == (2, 0)


def test_converted_netlist_simulates_like_original():
    results = []
    for convert in (False, True):
        schematic = Schematic(rc_file)
        if convert:
            schematic.convert_to_netlist()
        for name, value in (("V1", 1), ("R1", 1), ("C1", 1), ("C1.IC", 0)):
            schematic.set_value(name, value)
        results.append(final_value(schematic, "V(C1)", screen=1, step=1e-3))

    assert results[1] == pytest.approx(results[0])


def test_component_state_open():
    schematic = make_rc()
    schematic.set_component_state("R1", "open")
    assert final_value(schematic, "V(C1)") == pytest.approx(0, abs=1e-6)


def test_add_variable_with_formula():
    schematic = make_rc()
    schematic.add_variable("k", "=2*1000")
    assert schematic.get_text("k") == "=2*1000"
    assert schematic.get_value("k") == 2000


def test_failed_add_variable_leaves_no_variable():
    schematic = Schematic.new()
    with pytest.raises(Exception, match="error in formula"):
        schematic.add_variable("k", "=((")

    with pytest.raises(Exception):
        schematic.get_value("k")

    # the name is free to be used again
    schematic.add_variable("k", 1)


def test_z_meter_and_gamma_values():
    schematic = Schematic.new()
    schematic.add_component("V_V", "V1", nodes=(1, 0), V=1)
    schematic.add_component("Z_ZMG", "Z1", nodes=(1, 2))
    schematic.add_component("R_R", "R1", nodes=(2, 0), R=470)
    schematic.set_ac_source("V1")
    schematic.add_z_trace("Z1")
    schematic.add_y_trace("Z1")
    schematic.add_gamma_trace()
    assert schematic.get_ac_trace_names() == ["Z(Z1)", "Y(Z1)", "Gamma"]

    schematic.simulate_ac(start_frequency=10, stop_frequency=1e3, num_points=5)
    data = schematic.get_ac_data(["Z(Z1)", "Y(Z1)", "Gamma"])
    assert data["Z(Z1)"]["magnitude"].to_numpy() == pytest.approx(470)
    assert data["Y(Z1)"]["magnitude"].to_numpy() == pytest.approx(1 / 470)
    # reflection coefficient against the default 50 ohm reference
    assert data["Gamma"]["magnitude"].to_numpy() == pytest.approx(420 / 520)


def test_delete_all_traces_wrapper_on_drawn_schematic():
    schematic = Schematic(rc_file)
    schematic.add_trace("C1", "V")
    schematic.add_trace("R1", "V")

    assert NL5_DeleteAllTraces(schematic.circuit) == 0
    assert schematic.get_trace_names() == []


@pytest.mark.parametrize("source, expected", [("V_V", 1), ("I_I", 1)])
def test_source_pin_order(source, expected):
    # with the first pin on node 1, both sources drive node 1 positive. The
    # current source pushes 1 mA out of that pin into 1 kohm.
    schematic = Schematic.new()
    value = dict(V=1) if source == "V_V" else dict(I=1e-3)
    schematic.add_component(source, "S1", nodes=(1, 0), **value)
    schematic.add_component("R_R", "R1", nodes=(1, 0), R=1e3)
    assert final_value(schematic, "V(R1)") == pytest.approx(expected)


@pytest.mark.parametrize(
    "nodes, expected",
    [
        ((2, 0), 0),  # anode first: forward biased, ideal diode conducts
        ((0, 2), -5),  # reversed: blocks the whole supply voltage
    ],
)
def test_diode_pin_order(nodes, expected):
    schematic = Schematic.new()
    schematic.add_component("V_V", "V1", nodes=(1, 0), V=5)
    schematic.add_component("R_R", "R1", nodes=(1, 2), R=1e3)
    schematic.add_component("D_D", "D1", nodes=nodes)
    assert final_value(schematic, "V(D1)") == pytest.approx(expected, abs=1e-3)
