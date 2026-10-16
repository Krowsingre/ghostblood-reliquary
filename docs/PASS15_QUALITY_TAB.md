# Pass 15 - Integrated quality tab

The Home quality chooser no longer uses a QComboBox popup. `PATH_BAR_WIDTH = 488` is the canonical logical width for the URL path field, selected-quality field, and upward options tab. The tab is parented to Home, positioned from the selected field's actual rendered geometry, and stacked behind the function-bar panel so the panel's complete top section remains visible in front.

The options tab has straight sides where it rises behind the function bar and the same rounded top treatment as the closed path field. The selected row uses the approved restrained rose highlight. The selected field arrow points down while collapsed and flips upward while expanded.

Validation: architecture tests and the full available suite pass. Native Windows visual confirmation remains required for pixel-level rendering.
