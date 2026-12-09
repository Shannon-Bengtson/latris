"""The plugin modules, in the order they register: a central entry a new model type is added to.

Registration order is the order commands, routes and report sections appear in, so it is kept explicit
here (not as import statements, which formatters re-sort). A model type's module goes before the analysis
layers at the end, which add a result to every type that declares what they need (an uncertainty problem,
or being the whole map).
"""

MODULES = (
    "sd", "bn",  # first: SD's then BN's results lead the report, as before they registered
    "theory_of_change", "fault_tree", "bow_tie", "event_tree", "dag_estimation", "mcda", "ach", "decision_tree",
    "markov", "argument_map", "equation_model", "toc_impact", "sd_calibration", "survival", "causal",
    "fcm_steady_state", "fcm_indices", "global_sensitivity", "tornado", "influence", "network_measures",
)
