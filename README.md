# Introduction 
The QC notebook in the notebook folder was developed as a workflow to identify where NLD systems, FEMA data in the NLD, and the NFHL are not consistent. The output from the jupyter lab notebook is provided in excel and geopackage format.

# Getting Started
1.	Installation process
    -  Running the QC notebook in the notebook folderrequires jupyter lab which can be installed as part of Anaconda along the the python packages listed below. 
    -  The user must have existing access to FEMA data in the NLD to be able to access the private API.
    -  The user will need to create an "auth.txt" file within the main project folder and paste the authorized token into the text file before running the notebook.
         -  Users should not share their login or auth tokens with anyone. 
2.	Software dependencies
    -  python packages: jupyter lab, sys, os, numpy, csv, pandas, geopandas, requests, urllib, ssl, json, shapely, ipyleaflet, datetime, fiona
3.	API references
    -  QC process uses the public and private NLD API sites as well as FEMA's NFHL and preliminary NFHL API (REST) services. Functions failing in the code may be a result of the dependencies on internet connectivity and the operation of these APIs. 
