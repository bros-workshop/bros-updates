-- The parts of the real zone + peaceout fragments that matter inside the nested test (no binds/execs).
hl.layer_rule({ name = "hyprbro-zone", match = { namespace = "^hyprbro-zone$" }, no_anim = true })
hl.layer_rule({ name = "hyprbro-peace", match = { namespace = "^hyprbro-peace$" }, no_anim = true })
hl.layer_rule({ name = "hyprbro-peace-sendoff", match = { namespace = "^hyprbro-peace-sendoff$" }, no_anim = true })
hl.config({ misc = { key_press_enables_dpms = true, mouse_move_enables_dpms = true } })
