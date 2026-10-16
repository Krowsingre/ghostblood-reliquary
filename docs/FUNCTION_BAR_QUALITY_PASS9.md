# Pass 9 - function-bar quality morph

The download-quality confirmation step is embedded in the Home function bar. The URL field remains unchanged while the lower control row replaces Audio/Video and Download with the quality prompt, selector, Confirm, and Cancel controls. No second quality panel is painted below the function bar.

The quality-control container is parented to `download_card` and is transparent, so the existing stone surface remains the only function-bar surface. Its local geometry occupies the bottom 56 logical pixels of the existing 516 x 110 logical-pixel card. Entering and leaving the quality step animates only that embedded control row. The `download_card` geometry is never part of the quality-step animation.

Cancel restores the normal Audio/Video plus Download lower row. Confirm follows the existing controller flow and, when required, transitions onward to the folder picker only after the quality row has retracted. No resolver, execution-plan, staging, output-contract, or downloader behavior changed in this pass.

Native Windows GUI validation is still required to verify the exact animation timing and rendered spacing against the approved concept image.
