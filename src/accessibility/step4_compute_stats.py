import gc

import pandas as pd
from datetime import datetime
import shutil

import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from utils.grid2stat import grid2stat_threshold, grid2stat_weighted_average
from utils.csvutils import hypercube_to_timeseries

age_group_to_band = {
    "T":1,
    "Y_LT15":4,
    "Y_1564":5,
    "Y_GE65":6,
}

access_indicator_to_band = {
    "N1":1,
    "AN3":2,
    "AN5":2,
}

access_classes = {
    "healthcare" : {
        "TOTAL": lambda v:True,
        "GT_5_MN": lambda v: (v>=5*60), # & (v>=0),
        "GT_10_MN": lambda v: (v>=10*60), # & (v>=0),
        "GT_20_MN": lambda v: (v>=20*60), # & (v>=0),
        "GT_45_MN": lambda v: (v>=45*60), # & (v>=0),
    },
    "education" : {
        "TOTAL": lambda v:True,
        "GT_2_MN": lambda v: (v>=2*60), # & (v>=0),
        "GT_10_MN": lambda v: (v>=10*60), # & (v>=0),
        "GT_15_MN": lambda v: (v>=15*60), # & (v>=0),
        "GT_20_MN": lambda v: (v>=20*60), # & (v>=0),
    },
    "pharma" : {
        "TOTAL": lambda v:True,
        "GT_2_MN": lambda v: (v>=2*60), # & (v>=0),
        "GT_10_MN": lambda v: (v>=10*60), # & (v>=0),
        "GT_15_MN": lambda v: (v>=15*60), # & (v>=0),
        "GT_20_MN": lambda v: (v>=20*60), # & (v>=0),
    },
    "atm" : {
        "TOTAL": lambda v:True,
        "GT_2_MN": lambda v: (v>=2*60), # & (v>=0),
        "GT_10_MN": lambda v: (v>=10*60), # & (v>=0),
        "GT_15_MN": lambda v: (v>=15*60), # & (v>=0),
        "GT_20_MN": lambda v: (v>=20*60), # & (v>=0),
    },
    "evrp" : {
        "TOTAL": lambda v:True,
        "GT_500_M": lambda v: (v>=500), # & (v>=0),
        "GT_2000_M": lambda v: (v>=2000), # & (v>=0),
        "GT_5000_M": lambda v: (v>=5000), # & (v>=0),
    },
}


# use code DEG_URB
'''
TOTAL		Total		Y
DEG1_DEG2		Urban areas		Y
DEG1		Cities		Y
DEG2		Towns and suburbs		Y
DEG3		Rural areas		Y
NRP		No response		Y
UNK		Unknown		Y

130 = Urban Centre (was 30)
223= Dense Urban Custer (was 23)
222 = Semi dense Urban cluster (remains the same)
221 = Suburban/peri-urban grid cell (was 21)
313 = Rural cluster (was 13)
312 = Low density rural grid cell (was 12)
311 = Very low density rural grid cell (was 11)
310 = Water
'''
degurba_classes = {
    "TOTAL": lambda v:True,
    "DEG1": lambda v: v<200, # Cities
    "DEG2": lambda v: (v>200) & (v<300), # Towns and suburbs
    "DEG3": lambda v: (v>310), # Rural areas
    "DEG130": lambda v: v==130,
    "DEG223": lambda v: v==223,
    "DEG222": lambda v: v==222,
    "DEG221": lambda v: v==221,
    "DEG313": lambda v: v==313,
    "DEG312": lambda v: v==312,
    "DEG311": lambda v: v==311,
}




# function to determine the countries not covered by service and year
def region_filter(id_att:str, service:str, year:str):
    cnts = ["AT", "BE", "BG", "HR", "CY", "CZ", "DE", "DK", "EE", "FI", "FR",
            "EL", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
            "PL", "PT", "RO", "SK", "SI", "ES", "SE", "NO", "CH" ]
    if service == "education": cnts.remove("CH")
    if service == "education" and year != "2026": cnts.remove("MT")
    if service == "atm": cnts = ["PT"]
    if service == "pharma": cnts = ["BE", "CZ", "DE", "DK", "EE", "FR", "HR", "HU", "IT", "LU", "PT", "SE"]
    def out(r):
        id = r[id_att]
        # skip special ones for education
        #if service == "education" and id in ["ES51", "ES511", "ES512", "ES513", "ES514", "ITC2", "ITH1", "ITC20", "ITH10", "ITH2", "ITH20"]:
        #    return False
        # if the id contains on of the country codes covered, then keep, else exclude
        for cnt in cnts:
            if cnt in id: return True
        return False
    return out



def compute_statistics(params, services=None, years=None):
    """
    Compute statistics for accessibility (thresholds number/percentages, averages and medians) and save to CSV and Parquet files.
    Structure: GEO,TIME,AGE,DEG_URB,STATINFO,UNIT,VALUE
    """

    sus = params["stat_units"]
    pop_rasters = params["pop_rasters"]

    # output folder
    output_folder = params["out_folder"]
    os.makedirs(output_folder, exist_ok=True)

    if services is None: services = params["accessibility_grid_versions"].keys()

    # resolution of the grids to use
    res_default = "1000"

    for su in sus.keys():
        region_id_att = sus[su]["id"]
        geo = su + "_" + sus[su]["version"]
        for service in services:

            years_ = years if years is not None else params["pois_datasets"][service].keys()

            for mode in params["modes_stats"][service].keys():
                grid_mode = params["modes_stats"][service][mode]["grid_mode"]
                mode_unit = params["modes_stats"][service][mode]["mode_unit"]
                coeff = params["modes_stats"][service][mode]["coeff"]

                ofo = output_folder + "euro_access_" + service + "_" + geo + "_" + mode + "_" + mode_unit + "_" + params["stats_versions"][service]
                if os.path.exists(ofo + ".parquet"): continue
                df = None

                for ai in params["access_indicator"][service]:

                    for year in years_:
                        for age_group in age_group_to_band.keys():
                            res = res_default if age_group == "T" else "1000"

                            print(datetime.now(), su, service, ai, mode, "(", grid_mode, mode_unit, coeff, ")", year, age_group, res)

                            # compute aggregated statistics, with masks
                            df_ = grid2stat_threshold(
                                population_path = pop_rasters[res],
                                population_band = age_group_to_band[age_group],

                                region_path = sus[su]["path"],
                                region_id_att = region_id_att,
                                region_filter = region_filter(region_id_att, service, year),

                                masks = [
                                    # accessibility threshold classes
                                    {
                                        "path" : params["out_folder"] + "euro_access_" + service + "_" + year + "_" + grid_mode + "_" + res + "m_" + params["accessibility_grid_versions"][service][year] + ".tif",
                                        "dim_name" : "STATINFO",
                                        "fun" : access_classes[service],
                                        "band" : access_indicator_to_band[ai],
                                        "coeff" : coeff
                                    },
                                    # degurba classes
                                    {
                                        "path" : params["degurba_grid_path"],
                                        "dim_name" : "DEG_URB",
                                        "fun" : degurba_classes,
                                        "band" : 1,
                                    },
                                ]
                            )
                            df_["TIME"] = year
                            df_["TRA_MODE"] = mode
                            df_["AGE"] = age_group
                            df_["ACCESS_INDIC"] = ai
                            df_["VALUE"] = df_["VALUE"].round()
                            df_["UNIT"] = 'NR'
                            df_ = df_.rename(columns={region_id_att: 'GEO'})



                            # compute percentages
                            # Get the totals (ACCESS_INDIC='T') for each GEO/TIME/AGE combination
                            totals = df_[df_['STATINFO'] == 'TOTAL'][['GEO', 'TIME', "ACCESS_INDIC", "TRA_MODE", 'AGE', "DEG_URB", 'VALUE']].rename(columns={'VALUE': 'TOTAL'})

                            # Merge totals back onto the full dataframe
                            df_merged = df_.merge(totals, on=['GEO', 'TIME', "ACCESS_INDIC","TRA_MODE", 'AGE', "DEG_URB"])

                            # Build the percentage rows
                            pc_rows = df_merged.copy()
                            pc_rows['VALUE'] = (pc_rows['VALUE'] / pc_rows['TOTAL'] * 100).round(2)
                            pc_rows['UNIT'] = 'PC'

                            # Drop the helper column and append
                            pc_rows = pc_rows.drop(columns=['TOTAL']).query("STATINFO != 'TOTAL'")

                            df_ = pd.concat([df_, pc_rows], ignore_index=True)



                            # merge
                            df = df_ if df is None else pd.concat([df, df_], ignore_index=True)


                            # compute averages and median, with masks
                            df_ = grid2stat_weighted_average(
                                indic_path = params["out_folder"] + "euro_access_" + service + "_" + year + "_" + grid_mode + "_" + res + "m_" + params["accessibility_grid_versions"][service][year] + ".tif",
                                indic_band = access_indicator_to_band[ai],
                                weight_path =  pop_rasters[res],
                                weight_band = age_group_to_band[age_group],
                                region_path=sus[su]["path"],
                                region_id_att=region_id_att,
                                region_filter=region_filter(region_id_att, service, year),
                                masks= [
                                        # degurba classes
                                        {
                                            "path" : params["degurba_grid_path"],
                                            "dim_name" : "DEG_URB",
                                            "fun" : degurba_classes,
                                            "band" : 1,
                                        },
                                    ]
                            )

                            df_["TIME"] = year
                            df_["TRA_MODE"] = mode
                            df_["UNIT"] = mode_unit
                            df_["AGE"] = age_group
                            df_["ACCESS_INDIC"] = ai
                            sec_to_mn = 60 if mode_unit == "MN" else 1 # to convert seconds to minutes if needed
                            df_["VALUE"] = (coeff * df_["VALUE"] / sec_to_mn).round(2)
                            df_ = df_.rename(columns={region_id_att: 'GEO'})

                            df = df_ if df is None else pd.concat([df, df_], ignore_index=True)
                            del df_


                if(su != "LAU"):
                    #TODO check which one fails for LAU
                    print(datetime.now(), "sort columns")
                    df = df[["GEO","ACCESS_INDIC","TRA_MODE","AGE","DEG_URB","STATINFO","UNIT","TIME","VALUE"]]
                    print(datetime.now(), "sort rows")
                    df = df.sort_values(["GEO", "TIME"])

                print(datetime.now(), "save compiled file")
                df.to_parquet(ofo + ".parquet")
                if(su != "LAU"):
                    df.to_csv(ofo + ".csv", index=False)

                if "deploy_target_folder" in params:
                    print(datetime.now(), "deploy file")
                    shutil.copy(ofo + ".parquet", params["deploy_target_folder"])
                    if(su != "LAU"):
                        shutil.copy(ofo + ".csv", params["deploy_target_folder"])

                #TODO move that
                '''
                if decompose_timeseries:
                    print(datetime.now(), "decompose by time series", su, service)

                    out_folder_d = output_folder + "stats_as_timeseries/" + geo + "/" + service + "_" + ai + "_" + mode + "_" + mode_unit + "/"
                    os.makedirs(out_folder_d, exist_ok=True)

                    hypercube_to_timeseries(df, out_folder_d)
                '''

                del df
                gc.collect()

