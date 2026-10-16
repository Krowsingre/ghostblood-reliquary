# Pass 22 - Browser and destination-path foundation

Pass 22 is intentionally limited to the first implementation pass of the approved download-location concept.

## Native Explorer correction

The Pass 21 bridge created the raw Explorer host correctly, but `IExplorerBrowser::SetRect` was declared with a pointer for the `RECT` argument. The COM method requires `HDWP*` followed by `RECT` by value. Pass 22 corrects that signature, corrects `FVM_DETAILS` to Windows value 4, requests redraw of the visible host, and extends native validation to require `GetCurrentView` to return an actual Shell view.

## Function-bar navigation

The download-location form keeps Ghostblood's existing path field. Large Home / Up / Roots stone buttons are removed from this Home workflow and replaced by compact Explorer-style Back, Forward, Locations, and Up glyph controls on the same row as the path. Home and This PC remain accessible from Locations. The separate Preferences folder picker is unchanged.

## Destination preview

For a single pending item, the existing path control now previews `folder + filename`. The filename is a distinct red text component when the path field is not being actively edited. The location function bar widens and remains centered so adding the navigation strip does not collapse the established path field.

Artist metadata field population, missing-artist placeholder language, rename-field population, live synchronization into the path preview, and grouped metadata-field collapse are intentionally deferred to the next pass.
