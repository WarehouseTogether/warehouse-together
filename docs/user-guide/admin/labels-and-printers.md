# Labels and printers

An administrator connects printers and maintains label designs. Operators then print from a page, the Packing Bench or the handset. This guide covers setting up a printer, proving it works, changing a label and dealing with a failed job.

## How printing works

1. Someone presses **Print**, or a process asks for a label.
2. The system adds a job to the **Print Queue**.
3. The print worker, a separate background service, collects the job and sends it to the printer over the network.
4. The job becomes `completed`, or `failed` with an error.

**Completed** means the data was sent to the printer. It does not prove that a label came out. A printer that is out of labels may still accept a job.

The print worker is optional and is not running until someone enables it. If jobs stay `queued`, check it first. See [the print worker guide](../../components/print-worker/overview.md).

Report and document pages work differently. Their **Print** button opens the browser's own print window, so they use the printers installed on that computer and do not need the print worker.

## Add a printer

You need the printer's fixed network address. The computer running the print worker must be able to reach it.

1. Open **Admin → Printing → Printers** and press **Add Printer**.
2. Fill in the fields below and save.
3. Select the printer and press **Test Print**.
4. Check that a label comes out, that it is not cut off, and that a scanner reads it.

| Field | What to enter |
| --- | --- |
| **Code** | A short identifier, such as `PACK01`. It cannot be changed later. Label pages and handset apps can refer to it. |
| **Name**, **Description** | What people will recognise, such as "Packing bench 1". |
| **Type** | **Label Printer** or **Document Printer**. Labels print only on a label printer. |
| **Driver** | The language the printer uses. Choose **ZPL (Zebra)** for label pages. |
| **Connection Type** | Choose **Network (TCP/IP)**. See the limit below. |
| **Host/IP Address** | The printer's network address. |
| **Port** | `9100` unless the printer is set differently. |
| **DPI** | The print head's resolution. The default is 203. |
| **Media Width** and **Media Height** | The label size in millimetres. |
| **Active** | Only active printers can be used. |

**Only network connections print.** The form also offers USB and CUPS queue, and its note says USB printers are detected automatically. Jobs for either kind fail. Connect a USB-only printer through a network print server that accepts raw data on a port.

**Test Print** works for active ZPL label printers. Use **Make Inactive** when you take a printer out of use. If you replace a printer, you can keep the same code and change its address, so pages and processes carry on working.

## Print a label

Operators normally print from the scanner, with **Print or Reprint Label**. They scan the container and choose the label, printer and copies. See [stock enquiry, label reprinting and inbound arrival](../../warehouse-processes/handset-enquiry-print-arrival.md).

The supplied label is the **Licence Plate Label**. It shows a container's identifier as a barcode on a 100 × 150 mm label. Its page is **Stock → Containers → Licence Plate Label**, and it needs to be told which container to use. It has no box to type one in, so open it from a link or button that passes the container, or add the container to the address, for example `#/pages/lbl_licence_plate?container_id=PAL-0042`.

1. Check the preview.
2. Choose the printer and the number of **Copies**.
3. Press **Print**. The page confirms the job number.

The page remembers the printer you last used in that browser. Before that, it suggests the label's own default printer, or the first active label printer.

## Change a label

Labels are pages, so they are listed under **Admin → Printing → Label Pages**. **Open** shows the label and **Manage Labels** opens **Page Manager** filtered to labels. To design one, open it, choose **Enter Design mode** from the account menu and press **Configure page**.

| Tab | What you do there |
| --- | --- |
| **Parameters** | Define what the label needs, such as `container_id`. |
| **Datasets** | Write the queries that fetch the values to print. **Preview** shows the result. |
| **Design** | Place text, barcodes, QR codes and lines on the label. |
| **Template ZPL** | See or write the printer code directly. |
| **Media** | Set the width, height, print density and orientation. |
| **Print** | Set the default printer code and number of copies. |
| **Permissions** | Choose the groups that can print it. |

To add a field to the design:

1. On **Design**, use **Add Elements** and place the new element on the **Design Surface**.
2. In **Properties**, set its position and size in millimetres.
3. Set **Value Source** to fixed text, or to an expression that reads a dataset or parameter.
4. Check **Rendered Preview**.
5. Press **Deploy to Server**, then check **Version Control** shows a new live version.
6. Print one and scan it.

The design creates the ZPL. If you edit **Template ZPL** by hand, a later change in **Design** creates it again, so choose one way of working for each label. To make a second label, duplicate the supplied page and change the copy. The copy needs its groups assigning. See [pages](pages.md).

Match **Media** to the labels in the printer. Print density is in dots per millimetre: 8 for a 203 DPI printer and 12 for a 300 DPI printer. A label designed at the wrong density prints at the wrong size.

## Follow the print queue

**Admin → Printing → Print Queue** refreshes every 5 seconds.

| Status | Meaning |
| --- | --- |
| `queued` | Waiting for the print worker. |
| `processing` | The worker has collected it. |
| `completed` | The data was sent to the printer. |
| `failed` | It could not be sent. **Error** says why. |
| `cancelled` | Someone cancelled it, or it was replaced by an authorised reprint. |

- **View** shows the job.
- **Cancel Job** stops a job that is still `queued`.
- **Reprint** adds a new job with the same content and the same number of copies. It works on finished jobs only.

The worker never sends the same job again by itself, because that could produce a second label for one container. Check the printer before you reprint. If a duplicate comes out, destroy it.

## When it is not clear whether a label printed

**Admin → Operations** lists failed jobs, and jobs waiting or processing for more than 10 minutes. Go to the printer first, then choose:

- **Confirm printed** if the label is there. The job becomes completed.
- **Authorise reprint** if it is not. The old job is cancelled and all its copies are queued under a new number.

For example, job 512 asked for 4 labels and failed. Two came out. **Authorise reprint** prints all 4 again, so destroy the first 2 and use the new set.

## Problems and what to do

| Problem | What to check |
| --- | --- |
| Every job stays `queued` | The print worker is not running or cannot connect. **Operations** shows **Check print worker** when it has not been heard from for 3 minutes. |
| Jobs for one printer fail | Its power, address and port, and whether the worker can reach it on the network. |
| "USB printing is not yet supported" | Change the printer to a network connection. |
| `completed` but no label | Paper, ribbon, a paused printer, or the wrong address. |
| Label cut off or the wrong size | **Media** and the printer's label size and density. |
| Printer code text comes out instead of a label | The printer is not in ZPL mode, or a label was sent to a different kind of printer. |
| The printer is not in the list | It is inactive or is not a **Label Printer**. |

## Related guides

- [Packing](../../warehouse-processes/outbound/packing.md)
- [Monitoring](monitoring.md)
- [Print worker](../../components/print-worker/overview.md), for enabling the service
