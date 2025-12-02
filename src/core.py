import numpy as np
from matplotlib import pyplot as plt
import pathlib as pl
import os
import csv
import geopandas as gpd
import rasterio
import pandas as pd
from osgeo import gdal
import requests
import urllib.parse
import urllib.request
import ssl
import json
from shapely.geometry import shape
#from sidecar import Sidecar
import ipyleaflet as ipy
from IPython.display import clear_output
import numpy
from shapely.wkt import loads
import datetime
import fiona
import matplotlib.colors as colors



def sys_info_qc(gdf,quarter_start_date):
    '''
    Peforms logical checks on system info data for qc
    
    :param gdf: system info geodataframe
    :param quarter_start_date: pd.Timestamp of the start of the current quarter

    :return: tuple of (geodataframe with qc fields, geodataframe of qc fails)
    '''
    gdf['lastEditedDate'] = gdf['lastEditedDate'].apply(lambda x : pd.Timestamp(x).tz_localize(None))
    last_edit = 'lastEditedDate'
    firm_update = 'firm_date'
    prelim_update = 'prelim_date'
    #remove any 0 entries
    gdf.loc[gdf[firm_update] == 0,firm_update] = pd.Timestamp(1900, 1, 1, 0)
    gdf.loc[gdf[prelim_update] == 0,prelim_update] = pd.Timestamp(1900, 1, 1, 0)
    gdf['new_eff_firm'] = numpy.where((gdf[last_edit] < gdf[firm_update]) & (gdf[firm_update] > quarter_start_date),'True','False')
    gdf['prelim_eff_firm'] = numpy.where((gdf[last_edit] < gdf[prelim_update]) & (gdf[prelim_update] > quarter_start_date),'True','False')
    mapping_issue_notes = ['PAL Note Still on FIRM','Seclusion Note Still on FIRM','None: Protection Shown without Accreditation Note']
    gdf['firm_note_mapping_issue'] = numpy.where((gdf['mappingIssue'] == 'No Mapping Issue') & (gdf['accreditationNote'].isin(mapping_issue_notes)),'True','False')
    gdf['pal_combo_issue'] = numpy.where((gdf['mappingIssue'].apply(lambda x : str(x).find('PAL')) < 0) & (gdf['accreditationNote'] == 'PAL Note Still on FIRM'),'True','False')
    gdf['more_than_1_region'] = numpy.where(gdf['femaRegion'].str.len() > 3, 'True','False')   
    fail_mask = (gdf['new_eff_firm'] == 'True') | (gdf['prelim_eff_firm'] == 'True') | (gdf['firm_note_mapping_issue'] == 'True') | (gdf['pal_combo_issue'] == 'True') | (gdf['more_than_1_region'] == 'True')
    qc_out = gdf.loc[fail_mask]
    return gdf, qc_out

def gpk_formatting(gdf):
    '''
    Docstring for gpk_formatting
    
    :param gdf: Description
    '''
    #convert timestamps to strings
    for col in gdf.columns.to_list():
        if str(gdf[col].dtype) != 'geometry':
            gdf[col] = gdf[col].astype(str)
    return gdf
    
def missing_system_info_reaches(systems,system_info_gdf):
    '''
    compares nld system ids to fema system info ids to find missing system info reaches
    
    :param systems: list of nld systems
    :param system_info_gdf: reach geodataframe from fema system info api
    :return: dataframe of systems missing system info reaches
    '''
    sys_info_ids = system_info_gdf['systemId'].to_list()
    systems['missing'] = numpy.where(systems['system_id'].isin(sys_info_ids),'False','True')
    return systems.loc[(systems['missing'] == 'True') & (systems['system_type'] != 'Channel')]

def get_fema_data(table:str,sys_ids:list,token:str,output = []):
    '''
    API call to FEMA NLD private api to get system info data for qc
    
    :param table: FEMA table name in the NLD. Should always be sys-info for qc
    :type table: str
    :param sys_ids: list of system ids to query
    :type sys_ids: list
    :param token: private nld api token generated from nld_auth website
    :type token: str
    :param output: optional list of existing output data to append to before returning
    '''
    headers = {'Authorization': token}
    total = len(sys_ids+output)
    s = requests.Session()
    while len(sys_ids) > 0:
        for sys in sys_ids:
            url = 'https://levees.sec.usace.army.mil/private/api/fema-fast/'+table+'?systemId='+str(sys)
            if s.get(url,headers=headers).status_code == 200:
                r = s.get(url,headers=headers)
                try:
                    response = json.loads(r.content)
                except:  
                    print('bad json respond. moving to next system')
                    get_fema_data(table,sys_ids,token, output)
                for reach in response:
                    output.append(reach)
                sys_ids.remove(sys)
                clear_output(wait=True)
                print(len(output))
            else:
                print('error with api \n trying again')
                get_fema_data(table,sys_ids,token, output)
    return output

def get_firm_panel_date(esri_geo,out_field):
    '''
    ESRI REST query to get latest firm panel date
    
    :param esri_geo: esri compatible geometry
    :param out_field: name of field to extract date from
    '''
    api_base = 'https://hazards.fema.gov/gis/nfhl/rest/services/MapSearch/MapSearch_v5/MapServer/0/query'
    param = {'geometry': esri_geo, 'geometryType': 'esriGeometryPolyline','f':'json','outFields':out_field,'returnGeometry':'false'}
    try:
        response = esri_rest_query(api_base,param)
    except:
        response = {'features': None}
    date = 0 #epoch date placeholder
    if response:
        if 'features' in response.keys():
            if response['features']:
                for feature in response['features']:
                    epoc = feature['attributes'][out_field]
                    if epoc:
                        if epoc > date:
                            date = feature['attributes'][out_field]
                act_date = datetime.datetime(1970,1,1)+datetime.timedelta(seconds=(date/1000))
                date = pd.Timestamp(act_date)
    return date
    

def get_prelim_panel_date(esri_geo,out_field):
    '''
    ESRI REST query to get latest prelim panel date
    
    :param esri_geo: esri compatible geometry
    :param out_field: name of field to extract date from
    '''
    api_base = 'https://hazards.fema.gov/gis/nfhl/rest/services/PrelimPending/Prelim_NFHL/MapServer/2/query'
    param = {'geometry': esri_geo, 'geometryType': 'esriGeometryPolyline','f':'json','outFields':out_field,'returnGeometry':'false'}
    try:
        response = esri_rest_query(api_base,param)
    except:
        response = {'features': None}
    date = 0 #epoch date placeholder
    if response:
        if 'features' in response.keys():
            if response['features']:
                for feature in response['features']:
                    epoc = feature['attributes'][out_field]
                    if epoc:
                        if epoc > date:
                            date = feature['attributes'][out_field]
                act_date = datetime.datetime(1970,1,1)+datetime.timedelta(seconds=(date/1000))
                date = pd.Timestamp(act_date)
    return date
    
def config_fema_data(df:pd.DataFrame):
    '''
    Function to map fema system info codes to descriptions
    
    :param df: dataframe of fema system info list
    :type df: pd.DataFrame
    '''
    fields = ['firmStatus','accreditationNote','mappingIssue','mappingPathForward']
    sys_info_key ={'firmStatus':{1:'Accredited Levee System',
                                 2:'Provisionally Accredited Levee (PAL) System',
                                 3:'AR',
                                 4:'A99',
                                 5:'Non-Accredited Levee System',
                                 6:'No Regulatory Flood Hazard Information Published by FEMA',
                                 7:'No Data Entered'},
                   'accreditationNote':{1:'Accredited on FIRM',
                                        2:'Accredited on LOMR',
                                        3:'PAL Note Still on FIRM',
                                        4:'Seclusion Note Still on FIRM',
                                        5:'None: Non-Accredited on FIRM (pre-LAMP)',
                                        6:'None: Protection Shown without Accreditation Note',
                                        7:'None: Not Hydraulically Significant',
                                        8:'None: Natural Valley Acceptance',
                                        9:'None: LAMP SFHA',
                                        10:'None: LAMP Zone D',
                                        11:'None: Non-Accredited on FIRM - BFE is below toe',
                                        12:'No Data Entered'},
                  'mappingIssue':{1:'Seclusion',
                                   2:'Expired PAL',
                                   3:'Active PAL',
                                   4:'Mapped as Providing Protection, but 65.10 Data Not Available',
                                   5:'AR',
                                   6:'A99',
                                   7:'System Failure Due to Event',
                                   8:'No Mapping Issue',
                                   9:'Mapping Issue Resolved',
                                   10:'Levee not mapped on effective FIRM, map update needed',
                                   11:'No Data Entered'},
                  'mappingPathForward':{1:'Flood Risk Project - LAMP Phase 1-4',
                                         2:'Flood Risk Project - Natural Valley',
                                         3:'LAMP Initiation and Planning - LAMP Phases 1-3',
                                         4:'Map Revision - LAMP Phase 4',
                                         5:'Map Revision - Natural Valley',
                                         6:'Map Revision - Accreditation',
                                         7:'65.10 Data Provided or Imminent',
                                         8:'No Mapping Issue',
                                         9:'No Data Entered'},
                   'historicalAccreditationStatus':{1:'Accredited Levee System',
                                 2:'Provisionally Accredited Levee (PAL) System',
                                 3:'AR',
                                 4:'A99',
                                 5:'Non-Accredited Levee System',
                                 6:'No Regulatory Flood Hazard Information Published by FEMA',
                                 7:'No Data Entered'},
            }
    for field in fields:
        df[field] = df[field].map(sys_info_key[field])
    df = df.loc[df.geometry.isnull()== False]
    return df
                   
    
def df_to_gdf(df,geo_field,crs):
    '''
    Conversion of dataframe with wkt geometry to geodataframe
    
    :param df: system info dataframe
    :param geo_field: field that contains geometry
    :param crs: epsg code for coordinate reference system
    '''
    df[geo_field] = df['geometry'].apply(lambda x: wkt_loads(x))
    df = df.dropna(subset=[geo_field])
    gdf = gpd.GeoDataFrame(df).set_geometry(geo_field)
    gdf = gdf.set_crs(epsg=crs)
    return gdf

def df_to_gdf_geojson(df,geo_field,crs):
    df[geo_field] = df['geometry'].apply(lambda x: geoson_loads(x))
    df = df.dropna(subset=[geo_field])
    gdf = gpd.GeoDataFrame(df).set_geometry(geo_field)
    gdf = gdf.set_crs(epsg=crs)
    return gdf

def geoson_loads(x):
    try:
            return shape(x)
    except Exception:
        return None
    
def wkt_loads(x):
    if type(x) == dict:
        if 'objects' in x.keys():
            if 'collection' in list(x['objects'].keys()):
                x = route_to_wkt(x)
            else:
                pass
        elif 'MultiPolygon' == x['type']:
            x = areas_to_wkt(x)
    try:
            return loads(x)
    except Exception:
        return None

def route_to_wkt(df_geom_col):
    wkt_line = df_geom_col['type'] +' ('
    for point in df_geom_col['coordinates'][0]:
        if point == df_geom_col['coordinates'][0][0]:
            pass
        else:
            wkt_line+=', '
        point_str = [str(y) for y in point]
        tmp_ln = ' '.join(point_str)
        wkt_line+=tmp_ln
    wkt_line+=')'
    return wkt_line

def areas_to_wkt(df_geom_col):
    wkt_area = df_geom_col['type'] +' ('
    for polygon in df_geom_col['coordinates']:
        wkt_area+='('
        for area in polygon:
            wkt_area+='('
            for i in range(len(area)):
                if i == 0:
                    pass
                else:
                    wkt_area+=', '
                point_str = [str(y) for y in area[i]]
                tmp_ar = ' '.join(point_str)
                wkt_area+=tmp_ar
            wkt_area+=')'
            if area != polygon[-1]:
                wkt_area+=','
        wkt_area+=')'
        if polygon != df_geom_col['coordinates'][-1]:
            wkt_area+=','
    wkt_area+=')'
    return wkt_area

def nld_auth(email:str,password:str): 
    ##not yet working because of recaptcha
    url = 'https://levees.sec.usace.army.mil/auth/login.jsx'
    payload = {'user':email,'password':password}
    r = requests.post(url,data=payload)
    response = json.loads(r.content)
    return response


class nld_api_class:
    def __init__(self,system_id):
        self.system_id = system_id
        self.feat = {}
        
    def get_geometry(self,feature_c):
        data = nld_api_public_features(feature_c,self.system_id)
        for d in data:
            d['geometry'] = shape(d['geometry'])
        gdf = gpd.GeoDataFrame(data).set_geometry('geometry')
        self.feat[feature_c] = gdf

def get_private_nld_system_ids(pPath,token):
    '''
    Docstring for get_private_nld_system_ids
    
    :param pPath: Input folder that contains _allStates.csv
    :param token: token string for private nld api access
    :return: DataFrame of system information
    '''
    ##Get States
    csvLink = os.path.join(pPath,"_allStates.csv")
    stateNm = []
    with open(csvLink,'rt') as csvFile:
        csvReader = csv.reader(csvFile)
        for row in csvReader:
                stateNm.append(row[0])
    
    ## hit api
    nld_api = []
    dup_check = []
    
    headers = {'Authorization': token}
    s = requests.Session()
    
    for state in stateNm:
        api_base = 'https://levees.sec.usace.army.mil/private/api/systems/query?'
        param = {'format': 'json','as':'system','in':'@state:'+state}
        try:
            respond = s.get(api_base,params=param,headers=headers)
        except:
            print("url req Fail")
        features = json.loads(respond.content)
        
        #store select api response fields, ignore duplicate cross state systems and systems without geometry
        for f in features:
            if f['id'] not in dup_check and 'coords' in f.keys():
                # print(f)
                for extra in ['peopleAtRisk','structuresAtRisk','financialRisk', 'lengthInMiles']:
                    if extra not in f.keys():
                        f[extra] = 0
                nld_api.append([f['id'],f['femaRegion'],f['lengthInMiles'],f['states'],f['systemType'],f['peopleAtRisk'],f['structuresAtRisk'],f['financialRisk']])
            dup_check.append(f['id'])
    
        print ("obtained",str(len(features)),"system ids for",state)
    systems = pd.DataFrame(nld_api,columns = ['system_id', 'region','miles','state','system_type','peopleAtRisk','structuresAtRisk','propertyValue'])
    return systems
        
def get_public_nld_system_ids(pPath):
    '''
    Docstring for get_public_nld_system_ids
    
    :param pPath: Input folder that contains _allStates.csv

    :return: DataFrame of system information
    '''
    ##Get States
    csvLink = os.path.join(pPath,"_allStates.csv")
    stateNm = []
    with open(csvLink,'rt') as csvFile:
        csvReader = csv.reader(csvFile)
        for row in csvReader:
                stateNm.append(row[0])
    
    ## hit api
    nld_api = []
    dup_check = []
    for state in stateNm:
        api_base = 'https://levees.sec.usace.army.mil:443/api/systems/query?'
        param = {'format': 'json','as':'system','in':'@state:'+state}
        try:
            respond = requests.get(api_base,param)
        except:
            print("url req Fail")
        features = json.loads(respond.content)
        
        #store select api response fields, ignore duplicate cross state systems and systems without geometry
        for f in features:
            if f['id'] not in dup_check and 'coords' in f.keys():
                # print(f)
                for extra in ['peopleAtRisk','structuresAtRisk','financialRisk', 'lengthInMiles']:
                    if extra not in f.keys():
                        f[extra] = 0
                nld_api.append([f['id'],f['femaRegion'],f['lengthInMiles'],f['states'],f['systemType'],f['peopleAtRisk'],f['structuresAtRisk'],f['financialRisk']])
            dup_check.append(f['id'])
    
        print ("obtained",str(len(features)),"system ids for",state)
    systems = pd.DataFrame(nld_api,columns = ['system_id', 'region','miles','state','system_type','peopleAtRisk','structuresAtRisk','propertyValue'])
    return systems
    

def list_directories():
    '''List directories for the current directory
    '''
    li_dirs = [folder for folder in os.listdir(os.getcwd()) if os.path.isdir(os.path.join(os.getcwd(), folder))]
    return li_dirs

def list_files(path: str, file_type: str):
    '''Create a list in the directory given by the path string
    '''
    li_files = [file for file in os.listdir(path) if os.path.splitext(file)[-1] == file_type]
    li_all_files = list()
    for file in li_files:
        li_all_files.append(os.path.join(path, file))
    return li_all_files

#Bounds based on geometry of geodateframe limits
def bounds_lat_lon(geo_df: gpd.GeoDataFrame, Buffer: float, Coord_System: int):
    bounds = geo_df['geometry'].bounds
    min_lon, min_lat, max_lon, max_lat = bounds.iloc[0]- Buffer
    pd.DataFrame(bounds.iloc[0]- Buffer).T
    return pd.DataFrame(bounds.iloc[0]- Buffer).T

def rectangular_bounds(geo_df: gpd.GeoDataFrame, Buffer_Factor: float, Coord_System: int, Output_path: str):
    Rectangle=geo_df['geometry'].envelope
    Rectangle = Rectangle.to_crs(epsg = Coord_System)
    RectangleBuffer = Rectangle.scale(Buffer_Factor, Buffer_Factor)
    RectangleBuffer.to_file(Output_path)
    return RectangleBuffer.bounds



def get_esri_JSON(feat,sr):
    '''Translates geodataframe polygon geometry to esri json format
       for querying esri rest services'''
    coordinates = []
    if feat['type'].find('Polygon')>=0:
        if feat['type'] =='MultiPolygon':
            for poly in feat['coordinates']:
                coordinates.append(poly)
            if len(coordinates[0][0]) == 3:
                z = 'true'
                m = 'false'
            elif len(coordinates[0][0]) == 4:
                z = 'true'
                m = 'true'
            else:
                z = 'false'
                m = 'false'
        elif feat['type'] == 'Polygon':
            coordinates = feat['coordinates']
            if len(coordinates[0]) == 3:
                z = 'true'
                m = 'false'
            elif len(coordinates[0]) == 4:
                z = 'true'
                m = 'true'
            else:
                z = 'false'
                m = 'false'

        esri = {"hasZ" : z,
                "hasM" : m,
                "rings":[coordinates],
                "spatialReference":{'wkid':sr}} #translate geometry variables to esri polygon format

    elif feat['type'].find('Line')>=0:
        coordinates = feat['coordinates']
           
        if len(coordinates[0]) == 3:
            z = 'true'
            m = 'false'
        elif len(coordinates[0]) == 4:
            z = 'true'
            m = 'true'
        else:
            z = 'false'
            m = 'false'

        esri = {"hasZ" : z,
                "hasM" : m,
                "paths":[listit(coordinates)],
                "spatialReference":{'wkid':sr}} #translate geometry variables to esri polygon format
    else:
        return ['Not a geometry feature']

    return esri

def listit(t):
    '''
    subfunction to help convert nested tuples to lists
    
    :param t: coordinates in json format
    '''
    return list(map(listit, t)) if isinstance(t, (list, tuple)) else t

def esri_rest_query(service:str,parameters:dict) -> list:
    '''
    takes a url and parameters to 
    query arcGIS REST service for information
    SSL bypassed because of 1 case of verification
    error. This will be updated if an alternative source can be located
    '''
    gcontext = ssl.SSLContext()  # Needed to bypass SSL verification issue
    data = urllib.parse.urlencode(parameters)
    data = data.encode('ascii') # data should be bytes
    req = urllib.request.Request(service, data)
    with urllib.request.urlopen(req,context=gcontext) as response:
        projects = json.loads(response.read())
    return projects

def url_is_alive(url:str)-> bool:
    '''
    Checks that a given URL is reachable.
    :param url: A URL
    :rtype: bool
    '''
    request = urllib.request.Request(url)
    request.get_method = lambda: 'HEAD'

    try:
        urllib.request.urlopen(request)
        return True
    except urllib.request.HTTPError:
        return False


def nld_api_public_features(feature:str,system_id:str) -> dict:
    '''
    queries the nld api server to gather feature data
    '''
    url = 'https://levees.sec.usace.army.mil:443/api/'+feature+'?'
    parameters = {'system_id':system_id,'embed':'geometry','format':'geo'}
    r = requests.get(url,params=parameters)
    response = json.loads(r.content)
    return response

def nld_api_public_routes(system_id:str) -> dict:
    '''
    queries the nld api server to gather feature data
    '''
    url = 'https://levees.sec.usace.army.mil:443/api/system/'+system_id+'route?'
    parameters = {'embed':'geometry','format':'geo'}
    r = requests.get(url,params=parameters)
    response = json.loads(r.content)
    return response

def init_and_get_geo(wanted_ids: list,wanted_geometry:list) -> list:
    '''
    creates a nld system class and gpd geometry for the wanted data
    '''
    sys_data = []
    for sys_id in wanted_ids:
        sys = nld_api_class(sys_id)
        for geo in wanted_geometry:
            sys.get_geometry(geo)
        sys_data.append(sys)
    return sys_data

