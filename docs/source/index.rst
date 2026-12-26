:html_theme.sidebar_secondary.remove:

pypixie16
=========

.. rst-class:: lead

   Control, read, and analyze data from `XIA`_'s Pixie-16 digital pulse processors with
   Python: from the first look at a detector to your own data acquisition.

.. container:: buttons

   .. button-ref:: getting_started
      :color: primary

      Get started

   .. button-ref:: pixie16
      :color: primary
      :outline:

      Programs

   .. button-ref:: pixie16_package
      :color: primary
      :outline:

      Reference

   .. button-link:: https://github.com/FSIBT/pypixie16
      :color: primary
      :outline:

      GitHub

.. figure:: /images/scope-fwhm.png
   :figclass: shot
   :alt: The program pixie16-scope with the energy spectra of two detectors, and a fit of
         the largest peak of one of them.

   ``pixie16-scope`` shows spectra, traces, trigger filters, and the coincidence logic as
   the data comes in. The data here is simulated: a Na-22 source between two detectors.


Try it without a Pixie-16
-------------------------

With `uv <https://docs.astral.sh/uv/>`_, one command installs and starts the scope:

.. code-block:: console

   $ uvx --from pypixie16 pixie16-scope --dummy

Click **Load**, choose a list-mode file, for example `this one with traces
<https://github.com/FSIBT/pypixie16/raw/main/tests/files/traces/RUN-2026-12-11-00013-binary-2026-12-11-20-02-37-with-cfd-mod0.bin>`_,
and press **Start**. To control a module, you also need the `SDK`_ and the firmware from
XIA, see :doc:`getting_started`.


Read your data
--------------

.. grid:: 1 1 2 2
   :gutter: 3

   .. grid-item::
      :columns: 12 12 7 7

      .. literalinclude:: examples/read_events.py
         :language: python

   .. grid-item::
      :columns: 12 12 5 5

      .. image:: /images/read-events.png
         :class: shot
         :alt: The energy spectra of the two channels in the file

      Save it as a file and run it:

      .. code-block:: console

         $ uv run --with pypixie16 read_events.py

      The result is a pandas DataFrame. The reader is written in Rust and reads about
      2 GB/s, see :doc:`reading-list-mode-data`.


What you get
------------

.. grid:: 1 2 2 3
   :gutter: 3

   .. grid-item-card:: Live scope
      :img-top: /images/scope-single-channel-analysis.png
      :link: pixie16-scope
      :link-type: doc

      Look at traces and spectra, and tune the parameters while you watch their effect.

   .. grid-item-card:: Data acquisition
      :img-top: /images/daq.png
      :link: pixie16-daq
      :link-type: doc

      A window for your own pipeline: each task runs in its own process.

   .. grid-item-card:: Browse files
      :img-top: /images/binary-browser-filters.png
      :link: pixie16-binary-browser
      :link-type: doc

      All events of a file, their traces, and how the Pixie-16 filtered them.

   .. grid-item-card:: Coincidences
      :img-top: /images/coincidence.png
      :link: pixie16-coincidence
      :link-type: doc

      See which delays and windows make a coincidence, before you take data.

   .. grid-item-card:: Settings and runs from Python
      :link: pixie16-run
      :link-type: doc

      Every function of XIA's C library, and simpler ones on top: change settings by name,
      take spectra and list-mode data, save everything as JSON.

   .. grid-item-card:: Command line
      :link: pixie16-parameter-scan
      :link-type: doc

      Scan one or two parameters, change single settings, or convert old settings files.


Who is it for?
--------------

For everybody who takes data with a Pixie-16, or has files from one. You need no hardware
to read and analyze files, on Linux, macOS, and Windows.

We use it with revision F of the 500 MHz module and XIA's 64-bit library (3.3 or newer),
compiled with Visual Studio 2022 on Windows. Other modules may work as they are, but we
cannot test them. If something is missing, please open an `issue
<https://github.com/FSIBT/pypixie16/issues>`_.

It is developed in the `Fusion Science and Ion Beam Technology program
<https://atap.lbl.gov>`_ of `Lawrence Berkeley National Laboratory <https://www.lbl.gov>`_.
It is free and open source, under a BSD license.

.. toctree::
   :hidden:

   getting_started
   Programs and usage <pixie16>
   reading-list-mode-data
   Reference <pixie16_package>
   contributing

.. _XIA: https://xia.com/
.. _SDK: https://docs.pixie16.xia.com/
