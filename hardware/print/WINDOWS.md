# Printing from an app

Press **Ctrl+P** in the app that has the document. In BrOS Print, choose a printer,
copies, pages and any available paper, color or two-sided options. Choose **Preview
pages**, check the pages, then press **Print**. To change the page range, cancel
and open Print again. The app prepares those pages once. **Save as PDF** works
without a printer and asks for a new file.

If no printer appears, connect it by cable or to the same Wi-Fi. Print looks again
while the window is open. **Set one up in Hardware** closes Print and opens the
Printing page. After setup, return to the app and press **Ctrl+P** again.

A printer that accepts jobs can hold pages while it waits for paper. Refill the
tray and the status updates. If nothing was sent, correct the problem and try
again. If submission was uncertain, check the queue in Hardware and the output
tray before sending another copy. A queue receipt confirms submission only.

## USB printers in Firefox and Writer

Connect the printer while signed in, or leave it connected when you sign in.
Setup waits for an unlocked desktop. When **Ready to print** appears, open
Print in the app. Firefox and Writer use their own windows and may show the
whole queue name. If Print was already open, close and reopen it.

BrOS checks for driverless USB printing and exact matches in the offline
driver pack. A setup notice opens Hardware when there is no safe match.
The USB pass never looks on the network.

## Printers on Wi-Fi

Turn on your printer and connect it to the same network as this computer.

- In Hardware, choose **Find printer** and confirm the one-time search.
  Check a printer before choosing to set it up.
- In BrOS Print, if no printer is available, choose **Search once**.
  This search can set up compatible printers using the same identity and
  private queue rules as USB.

BrOS does not search the network for printers at sign-in or when you reconnect,
even on networks marked home or trusted. Earlier automatic discovery choices
stay saved but inactive. Neither button saves a network preference. A connection
change stops the search.

## Which window opens

| App | Observed on Wayland |
| --- | --- |
| Zathura | The desktop portal opened BrOS Print and the app supplied the PDF for preview. |
| Sandboxed GTK 3 PrintOperation client | With GTK_USE_PORTAL=1, the same portal opened BrOS Print. Selecting pages 1 and 3 produced a two-page PDF. |
| Firefox | Its preview stayed in Firefox. Print using system dialog opened a Firefox-owned GTK window even with GTK_USE_PORTAL=1. Forcing print.prefer_system_dialog skipped the preview. Leave it off. |
| LibreOffice Writer | Both GTK 3 and GTK 4 kept the soffice print window with UseSystemPrintDialog enabled and GTK_USE_PORTAL=1. Leave Writer unchanged. |

A sandboxed app using the public org.freedesktop.portal.Print interface talks to
org.freedesktop.portal.Desktop. PreparePrint returns settings and a token. Print
passes a file descriptor. The app needs no direct CUPS socket, printer device,
host home directory, unrestricted session bus or private backend permission for
this route. Granting those permissions cannot make an app use the portal.
These checks used a private session bus, simulated seat and queues, and no host
devices or network. The client ran in a sandbox without Flatpak's bus filter.
An installed Flatpak, real logind session and physical output remain unverified.

## Installation and recovery

Core's root printing hook registers the Print-only bros.portal descriptor under
/usr/local/share/xdg-desktop-portal/portals. The last uninstall removes the
unchanged descriptor. Core's user hook installs a D-Bus service and a small
dispatcher that loads the current release. The Hyprland preference takes effect
when the desktop portal next starts. Existing explicit Print choices are kept.
If only a generic or system configuration exists, the user override starts as a
copy of that file because the portal selects one whole file. Later changes to
the inherited file require updating that copy. Uninstall removes the marked
entry and discards the copy only when otherwise unchanged.

If the BrOS window cannot load, the dispatcher forwards the original request to
the GTK backend. A locked seat cancels. Once BrOS opens, it never retries via
GTK. One conversation runs at a time. An unused activation exits after three
seconds. A pending handoff waits for the app, cancellation, lock or disconnect.

The one-use token belongs to the requesting app and bus connection. The app
applies page ranges and layout once. The queue applies copies. A direct PDF
already has its pages. The window takes a sealed in-memory snapshot of a regular
PDF up to 512 MiB. Poppler renders one page at a time without network or home
access. The only remembered choice is a printer keyed by a hash of the app
identity. The dispatcher drops the document on close.
