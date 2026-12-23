# Min/max replenishment

Min/max replenishment rules help maintain the stock level of an item at a particular location. 

## Configure a min/max rule

On the platform, open **Replenishment → Replenishment Setup** and choose **Create Pickface**. A rule contains:

| Setting  | Meaning                                                                                     |
| -------- | ------------------------------------------------------------------------------------------- |
| Location | The destination pick location.                                                              |
| Item     | The SKU stored or picked there.                                                             |
| Owner    | The stock owner. The setup page requires an active owner belonging to the product's client. |
| Min      | The level below which replenishment is needed.                                              |
| Max      | The level to restore the location to.                                                       |

The application prevents duplicate rules for the same location, product, and owner, and requires min to be less than or equal to max. Use **Edit Min Max** from the setup list to change an existing rule.

## How the rule generates work

A task is created only when:

`current quantity + open replenishment quantity < min`

The requested move quantity is:

`max - (current quantity + open replenishment quantity)`

For example, with a minimum of 10, a maximum of 30, and 4 units currently in the location, the generated task requests 26 units. 

## Operational implications

Min/max replenishment is a stock policy. It can create larger top-up moves and may replenish ahead of immediate orders. Choose levels that reflect the pick face's capacity, expected usage, and the time needed to obtain stock from reserve.

The **Locations Below Min** page is an exception/worklist view. It is not the generator itself; a scheduler run or an authorised call to the replenishment generation process is required to create tasks.

## Checks before enabling a rule

- The destination is the intended pick location.
- The product and owner are compatible.
- The location has a suitable location type for picking.
- Source locations are marked **Replenish From** and contain available stock.
- The generation job runs often enough for the site's outbound activity.
