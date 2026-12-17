"""Source configuration for islands and providers."""

ISLANDS = {
    "kauai": {
        "name": "Kauai",
        "scrapers": [
            "breaking_news",
            "time_wheel",
            "info_kauai",
            "kauai_recovers",
            "weather_kauai",
            "tropical_outlook",
            "kiuc",
            "kauai_water",
            "verizon_mobile",
            "att_mobile",
            "hidot_status",
            "kauai_solid_waste",
            "usgs_water_levels",
            "ocean_water_quality",
            "opensky_live",
            "marinetraffic_kauai",
            "county_alerts",
            "kauai_now",
        ],
        # Page order. "strip" modules get a tile in the status summary.
        "sections": [
            {
                "title": "Live status",
                "strip": True,
                "modules": [
                    "weather_kauai",
                    "tropical_outlook",
                    "kiuc",
                    "kauai_water",
                    "verizon_mobile",
                    "att_mobile",
                    "usgs_water_levels",
                    "hidot_status",
                ],
            },
            {
                "title": "County & news",
                "nav": "County",
                "modules": [
                    "county_alerts",
                    "kauai_recovers",
                    "kauai_solid_waste",
                    "kauai_now",
                ],
                "collapsed": ["kauai_now"],
            },
            {
                "title": "Traffic & ocean",
                "modules": ["opensky_live", "marinetraffic_kauai", "ocean_water_quality"],
                "collapsed": ["opensky_live", "marinetraffic_kauai", "ocean_water_quality"],
            },
            {
                "title": "Reference",
                "nav": "Contacts",
                "modules": ["info_kauai", "time_wheel"],
                "collapsed": ["info_kauai", "time_wheel"],
            },
        ],
    }
}
