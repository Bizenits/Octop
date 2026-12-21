"""Mindpool work mode for Octop.

One package, two roles chosen per data directory:

* ``server`` — the company's Octop server: device enrollment, policy bundles,
  the model gateway, and the usage ledger.
* ``work`` — an employee's local work instance: enrolls with the server,
  applies the bundle, and reports usage.

With no role set the extension does nothing, so a personal instance stays
exactly upstream Octop.
"""

__version__ = "0.1.0"
