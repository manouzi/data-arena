"""Cohérence physique et temporelle des flux simulés."""
import numpy as np


def test_chronologie_commandes(res_demo):
    O = res_demo.orders
    live = ~O["cancel"] & (O["picked"] >= 0)
    assert (O["release"][live] >= O["created"][live]).all()
    assert (O["picked"][live] > O["release"][live]).all()
    assert (O["promise"] >= O["day"]).all()


def test_chronologie_expeditions(res_demo):
    O, S = res_demo.orders, res_demo.shipments
    h = S["handover"] >= 0
    assert (S["handover"][h] >= O["picked"][S["order"][h]]).all()
    d = S["is_delivered"]
    assert (S["delivered"][d] > S["handover"][d]).all()
    assert not (d & ~h).any()
    dup = S["dup"]
    assert (S["dup_ts"][dup] > S["delivered"][dup]).all()
    assert (S["n_att"][h] >= 1).all() and (S["n_att"][h] <= 3).all()


def test_annulees_non_expediees(res_demo):
    O, S = res_demo.orders, res_demo.shipments
    assert not O["cancel"][S["order"][S["handover"] >= 0]].any()
    rate = O["cancel"].mean()
    assert 0.005 < rate < 0.02


def test_stocks_positifs(res_demo):
    inv = res_demo.inventory
    assert (inv["onhand"] >= 0).all() and (inv["backorder"] >= 0).all()
    assert inv["stock_wait_orders"] < 0.03 * len(res_demo.orders["day"])


def test_effectifs(res_demo):
    H = res_demo.hr
    for k, pres in H["present"].items():
        plan = H["planned"][k] + H["temps"][k]
        assert (pres <= plan + 1e-9).all(), k
        assert (pres >= 0).all()


def test_pas_de_livraison_le_dimanche(res_demo):
    S, cal = res_demo.shipments, res_demo.cal
    d = S["delivered"][S["is_delivered"]] // 1440
    assert (cal.dow[d] != 6).all()
