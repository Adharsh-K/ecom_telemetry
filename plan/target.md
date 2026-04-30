#we are building a MVP for an ecommerce edge ai model to optmize conversion, and trigger campaigns and offerrs for user.as an mvp, we are buling for 3 sample typeso of ecommerce. 1)general cross category store 2) cosmetics store 3) quick commece grocery store.

#MOST IMPORTANT : THIS IS AN EDGE MODEL AND HENCE MUST BE LIGHT WEIGHT. THE LATENCY OF THE APP/BROWESER SHOULDE NOT EXCEED 200MS.

## cross category store
        when user clicks on a product, a session for that sku is started. then telemetry is analysied for friction, ferustration. we are predictiong the purchase propensity of that sku.
### Intent: spending time on the ratings/reviewpage, looking at similar procts,opening a product in a new tab, revisiing an alredy existing session on that sku boosts heavily propensity. while high category entroy in a session.filter for high price/sort by histest price decreses propensity. compare frequesy of purahcseof similar category, price range from user history. rageclicks and other firction fators decreses propensity.in total predict 3 heads.. purachse propensity, session exit in next 60 sec nd cart abandonment.

### for dataset, im consirdering rees46 dataset and retail rocket for session activity.
### explore how to implemet edge emodel. tabpfn/ mamba/ traditional ml modls like tress an dlight gbm


## cosmetic store ...this kind of store the price is similar and thsere some connection between sku annd categories.. here we focus on converting an entire cart and not just skus... wen a user searches for something, start session for that category... have parament like explored price range and intent of browing proucts... use time spent oon sku , finters applied, sku opend on new tab... rthese telemetry improve the puirchace propensity of that categoryu... tghe user migh jhop in multiple category likke fro a cosmetic, eleyliner , nail pain, sunscreen and the resulting categpry entriopy is not bad... adding to cart is a good evnet.. predict cart conversion rate with price range , purchasehistory etc....
taset that th emodel for
## for quick commrce, categpry entrroy is gresat as people carve a lot of things  and hence conversion rate would be higher. on this forget sku fcoust to cart conversion comoletely.. also current session behavioud takes precedence over previous behavoiur. mamba is prefered for time based telemetry analysis...


## i have put 4 folders with datasets in the parent folder. thier name as relevrt go through the firest few ebtries to get idea of the data

##the mvp should be a website.. home pagemust be 3 tiles. cross category , cosmetic an dquick.. omn click one of those, im taken to that store. simulate prof=duct page from dataset with which edge model for that was trained. and on selecting the relevent store, the edgme model starts wrking and shows analisis onthe left side of the pageas i use the session.. there ust be a button to exit sessionand strt new.
