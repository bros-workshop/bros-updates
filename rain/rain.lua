-- Sorted first in the bottom layer, so cursor plasma can draw over the wallpaper.
hl.layer_rule({ name = "hyprbro-rain", match = { namespace = "^hyprbro-rain$" }, order = 1, animation = "fade" })
