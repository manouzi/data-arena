"""Moteur du produit Data Arena : bac à sable SQL, persistance, missions, évaluation, progression, laboratoire.

Ce paquet est générique : il ne contient aucune connaissance des causes d'une mission.
Tout ce qui est scellé est lu dans ``sealed/`` et ``data/<profil>/truth.json`` uniquement
par les fonctions qui en ont le droit (indices à la demande, évaluation après soumission).
"""
