## How and where to change price

### JOBS - upload
Updates shopify non tracking items to be tracking,
then find the lowest price for items by checking on each vendor.
Updates the price, quantity, and vendor of items, 
with a guard that stops operation if too many items quantity drops to 0 or too many items price change by more than 30%.
Then updates google merchant with current info.

### Where are the pricing functions:
The price change happens in pricing.py _apply_vendor_shipping() and _select_lowest_vendor()\
_apply_vendor_shipping(): applies different shipping cost to each vendor, 
cleanest to change price here if it is temporary\
_select_lowest_vendor(): calculates lowest price and vendor, which is used to determine the final price