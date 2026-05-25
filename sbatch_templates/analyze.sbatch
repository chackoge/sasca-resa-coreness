#!/bin/bash
#SBATCH --time=04:00:00
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=32
#SBATCH --job-name=kcore_p1_fit_hi
#SBATCH --partition=secondary
#SBATCH --mem=64GB

set -euo pipefail

source /etc/profile.d/modules.sh
module load python/3.13.2
source /projects/illinois/eng/cs/chackoge/illinoiscomputes/abm/v5v6/citing_kinetics/SASCA-ReSA_series/coreness/coreness_venv/bin/activate

SUBDIR=/projects/illinois/eng/cs/chackoge/illinoiscomputes/abm/v5v6/citing_kinetics/SASCA-ReSA_series/coreness/p1_fit_hi
SHARED=/projects/illinois/eng/cs/chackoge/illinoiscomputes/abm/v5v6/citing_kinetics/SASCA-ReSA_series/coreness/scripts
DB=$SUBDIR/coreness_fit_hi.lbug

cd $SUBDIR

echo "=== build_db.py ==="
/usr/bin/time -v python $SHARED/build_db.py --subdir $SUBDIR --db-name coreness_fit_hi.lbug

echo "=== compute_kcore.py ==="
/usr/bin/time -v python $SHARED/compute_kcore.py --db $DB --output $SUBDIR/nodelist_kcore.csv

echo "=== planted_kcore_by_year.py ==="
/usr/bin/time -v python $SHARED/planted_kcore_by_year.py --db $DB --output $SUBDIR/planted_kcore_by_year.csv

echo "=== done ==="
