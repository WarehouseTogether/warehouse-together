---
description: Create a wave, choose and add its orders, move it on to released picks, or explain why it is not moving.
---
A wave goes through these stages: created, allocating, allocated, clustered into pick tasks, released.

- Allocation reserves stock and runs in the background. Queueing it does not reserve anything straight away.
- Clustering needs every line allocated. A wave short of stock waits until stock arrives or the balance is deferred.
- A wave profile can do allocation, clustering and release by itself. Check the profile before saying a person is needed.
- When a wave is not moving, read the wave, then its orders, then the allocation queue and the problem orders.

To wave orders:

1. Choose the orders: status NEW, not held or cancelled, most urgent ship-by date first. Leave out orders that are already
   in a wave. If the user gave no number, start with a small batch, such as 20, and say so.
2. Choose the wave profile. Its rules decide which orders it takes, such as single line or multi line. Orders that do not
   fit are left out, so make one wave for each profile you need.
3. Create the wave, or use an empty one that is still CREATED with the right profile. Then add all the orders in one go.
4. Read the wave again. Say which orders went in, and which did not and why.
5. Allocate it, unless its profile does that. Allocation takes a little while, so read the wave again before the next step.
6. Once every line is allocated, ask for clustering. When the pick tasks are made, release the wave.

Each step needs its own approval, and each needs the one before it to have worked. The Manage Wave page has a button for
each step. Reading it shows, in the fields ending in `_blocked`, why a step cannot be done yet. Its sections list the wave's
orders and lines. Orders are added on the Add Orders To Wave page. To add more than one change allows there, use the API.
