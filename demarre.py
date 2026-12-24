"""Seul fichier Python scellé dans Pistache.app. Le programme vit à côté : le mettre à jour ne change pas
la signature de l'application, donc macOS garde les autorisations déjà données."""
import os
import runpy

runpy.run_path(os.path.join(os.path.expanduser("~/Library/Application Support/Pistache"), "programme", "assistant.py"), run_name="__main__")
